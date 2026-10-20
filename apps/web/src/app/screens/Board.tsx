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
import { View } from '../Shell'
import { HeaderPipeline } from '../Pipeline'
import { IconCheck, IconPlay, IconPlus, IconRefresh } from '../icons'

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

/** A scene whose first picture has not arrived and has not failed: still being drawn. */
const drawing = (x: Scene) => !x.loaded && !x.failed

export function Board({ s }: { s: Studio }) {
  const picked = s.scenes.filter((x) => x.selected)
  const done = s.scenes.filter((x) => x.status === 'final').length
  const cost = picked.length * UPGRADE_COST
  const landed = s.scenes.filter((x) => x.loaded).length
  // Not while the draft was refused for credits: then nothing is being drawn, and a
  // progress line counting up from zero would be waiting for work that is not coming.
  const working = !s.shortfall && s.scenes.some(drawing)

  const open = (scene: Scene) => {
    s.setOpenScene(scene.id)
    s.go('scene')
  }

  return (
    <View
      action={
        <>
          <div className="why" data-bad={Boolean(s.shortfall)}>
            <span>
              {s.shortfall
                ? `${s.shortfall.short_by} credits short — you have ${s.shortfall.available}`
                : picked.length
                  ? `${picked.length} scene${picked.length > 1 ? 's' : ''} to finish · ${cost} credits`
                  : 'Tick the scenes worth finishing properly'}
            </span>
            <b>{`${s.balance} left`}</b>
          </div>
          <div className="gx-bar">
            <button
              className="btn"
              onClick={() => {
                s.clearShortfall()
                s.go(s.shortfall ? 'credits' : 'deliver')
              }}
            >
              {s.shortfall ? 'Get credits' : 'Skip to deliver'}
            </button>
            <button className="btn primary gx-grow" onClick={() => s.go('preview')}>
              <IconPlay size={16} />
              Preview
            </button>
          </div>
        </>
      }
    >
      {/* Where the work has got to, without a sentence — in the header, as on every step. */}
      <HeaderPipeline s={s} />

      <div className={`gx-board${working ? ' working' : ''}`}>
        <div className="gx-board-head">
          <div className="gx-board-title">
            <div className="kicker">{s.project}</div>
            <h1 className="gx-h1">{working ? 'Making your storyboard' : 'Storyboard'}</h1>
            <p className="gx-quiet">
              {working
                ? 'Each scene shows up here the moment it is drawn.'
                : 'Every scene has a quick draft. Tick the ones that carry the video to finish them properly.'}
            </p>
            {/* The same facts the old stat chips carried, said once and quietly. */}
            <p className="gx-facts gx-num">
              {s.scenes.length} scenes · {done} finished · {totalSeconds(s.scenes)}s
            </p>
          </div>

          {/* The running cost, beside the button that spends it. */}
          <div className="card gx-pick" role="group" aria-label="Scenes to finish">
            <span>
              <b className="gx-num">{picked.length}</b> selected ·{' '}
              <b className="gx-num">{cost}</b> credits
            </span>
            <button
              type="button"
              className="btn sm"
              onClick={s.upgrade}
              disabled={!picked.length}
              title={picked.length ? undefined : 'Tick a scene first'}
            >
              Finish properly
            </button>
          </div>
        </div>

        <div className="gx-board-body">
          {working ? <Progress landed={landed} total={s.scenes.length} /> : null}

          <div className="gx-frames">
            {s.scenes.map((scene, i) => (
              <Frame
                key={scene.id}
                n={i + 1}
                scene={scene}
                waiting={working && drawing(scene)}
                onPick={() => s.toggleScene(scene.id)}
                onRegen={() => s.regen(scene.id)}
                onOpen={() => open(scene)}
              />
            ))}
            <button type="button" className="gx-addframe" onClick={s.addScene}>
              <IconPlus size={20} />
              Add a scene
            </button>
          </div>
        </div>

        {!working && s.scenes.length ? (
          <p className="gx-quiet gx-board-foot">
            Open a scene to change its picture or its words, or to try it again.
          </p>
        ) : null}
      </div>
    </View>
  )
}

/**
 * How far the drafts have got.
 *
 * Only what is known: the plan exists (it is what these scenes are), and so many of so many
 * pictures have landed. Narration is not listed — nothing produces it yet, and a step that
 * never ticks is a progress bar that lies.
 */
function Progress({ landed, total }: { landed: number; total: number }) {
  return (
    <aside className="gx-progress" aria-live="polite" aria-label="Progress">
      <ol>
        <li className="done">
          <i aria-hidden="true">
            <IconCheck size={11} />
          </i>
          <span>
            Scenes planned
            <small className="gx-num">{total} scenes</small>
          </span>
        </li>
        <li className="now">
          <i aria-hidden="true" />
          <span>
            <span>
              Drawing drafts ·{' '}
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

function Frame({
  n,
  scene,
  waiting,
  onPick,
  onRegen,
  onOpen,
}: {
  n: number
  scene: Scene
  /** Its draft is on the way: a skeleton, with nothing to press until it lands. */
  waiting: boolean
  onPick: () => void
  onRegen: () => void
  onOpen: () => void
}) {
  const final = scene.status === 'final'
  const pending = waiting
  const idx = String(n).padStart(2, '0')
  const cls = [
    'gx-frame',
    pending && 'pending',
    scene.selected && 'sel',
    final && 'final',
    scene.failed && 'failed',
  ]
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
          onClick={final || pending ? undefined : onPick}
          disabled={pending}
          aria-pressed={final ? undefined : scene.selected}
          aria-label={`Scene ${n}: ${scene.line}${
            final ? ' (finished)' : scene.failed ? ' (did not finish)' : pending ? ' (drawing)' : ''
          }`}
        >
          <span className="gx-idx gx-num">{idx}</span>
          {pending ? null : (
            <span className="gx-tick" aria-hidden="true">
              {scene.selected || final ? <IconCheck size={11} /> : null}
            </span>
          )}
        </button>

        {pending ? null : (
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
        )}
        {scene.busy && scene.loaded ? <span className="gx-badge working">Working</span> : null}
        {/* A picture that did not finish says so on its card; ↻ beside it makes it again. */}
        {scene.failed && !scene.busy ? (
          <span className="gx-failed">
            Did not finish{scene.error ? ` — ${scene.error}` : ''}.
          </span>
        ) : null}

        {pending ? null : (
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
        )}
      </div>
      <p className="gx-frame-line">{scene.line}</p>
      <span className="gx-frame-len gx-num">
        {pending ? (scene.busy ? `${idx} · drawing…` : idx) : scene.time}
      </span>
    </div>
  )
}
