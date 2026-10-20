/**
 * Deliver — the last screen.
 *
 * It shows the finished video. That sounds obvious; it was the whole problem. This screen used
 * to be three rows with a small gradient rectangle beside each one — decoration, not a frame of
 * the video — so a creator who had planned, corrected and paid for a render reached the end of
 * the product without ever seeing it, and the only way to find out what they had made was to
 * download it and open it somewhere else.
 *
 * So: the player is the screen, large on the left, and what to do with it sits under it —
 * download, make it again, try again. Beside it, the redesign's column: one sentence saying
 * where things stand, the shapes as cards (each with its own state, and a tick to make it),
 * and the caption to post with it. Pressing a shape puts it in the player, because switching
 * between them is how you decide whether the square crop actually works.
 *
 * The post copy keeps its place: it is a different artefact from the captions burnt into the
 * video, and it genuinely differs per destination.
 */
import { useEffect, useState, type CSSProperties, type MouseEvent, type ReactNode } from 'react'

import { assetUrl, currentToken, downloadUrl } from '../../api/client'
import { fastDownload } from '../../api/download'
import { messageOf } from '../../api/errors'
import { mediaLink, useMediaLinkState } from '../../api/media'
import { usePostCopy, useLanguages } from '../../api/queries'
import { DESTINATIONS, SHAPES, shapeWord, type ShapeInfo } from '../data'
import type { Studio } from '../live'
import { HeaderPipeline } from '../Pipeline'
import { View } from '../Shell'
import { IconCheck, IconDownload, IconRefresh, IconSpark } from '../icons'

/**
 * What a render is doing at this much progress — the stages' shares in `stages.py`
 * (`CAPTIONS_PROGRESS`, `PREPARE_PROGRESS`, `ENCODE_PROGRESS`). It used to read the pipeline
 * strip, which marks both stages as running for the whole render, so it said "Putting the video
 * together" while the captions were still being drawn.
 */
function stepOf(done: number | null): string {
  if (done == null) return 'Waiting for its turn'
  if (done < 10) return 'Drawing the captions'
  if (done < 15) return 'Getting the footage ready'
  if (done < 100) return 'Putting the video together'
  return 'Finishing up'
}

/*
 * A word for the shapes people know by their look, ahead of the ratio: "Vertical · 9:16" is
 * read at a glance where "9:16" has to be worked out. The ratio stays, because it is what the
 * editor's menu calls it.
 */
const LOOK: Record<string, string> = {
  '9:16': 'Vertical',
  '1:1': 'Square',
  '16:9': 'Wide',
  '4:3': 'Classic',
  '2:1': 'Ultrawide',
  '3:4': 'Portrait',
}
const titleOf = (f: ShapeInfo) => (LOOK[f.id] ? `${LOOK[f.id]} · ${f.name}` : f.name)

type Format = 'idle' | 'working' | 'ready' | 'stale' | 'failed'

/** `m:ss`, for the finished video's length under the download. */
function clock(seconds: number): string {
  const t = Math.max(0, Math.round(seconds))
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, '0')}`
}

export function Deliver({ s }: { s: Studio }) {
  const { formats } = s
  const price = s.exportCredits

  /*
   * Which shape is on screen. Starts on the first one that is actually watchable, so arriving
   * here after a single render does not open on an empty frame with two finished videos one
   * click away.
   */
  //: Shapes with a file to show, current or not — the page opens on one of those.
  const ready = SHAPES.filter((f) => formats[f.id] === 'ready' || formats[f.id] === 'stale')
  //: Arriving from Export: the shape that was exported, held while it is made.
  //: Otherwise the shape picked in the editor, when it has been made; then whatever has been;
  //: then the editor's shape again, as the one to make.
  const [shape, setShape] = useState(
    () =>
      s.exportShape ??
      (ready.some((f) => f.id === s.editShape) ? s.editShape : ready[0]?.id) ??
      s.editShape,
  )
  //: Shapes there is something to make for: never made, made before the latest edits, or
  //: the last try did not finish.
  const remake = (id: string) =>
    (formats[id] ?? 'idle') === 'idle' || formats[id] === 'stale' || formats[id] === 'failed'
  /**
   * Which shapes the next Make will produce.
   *
   * A set rather than the one on screen: wanting two of the three is ordinary — a Short and a
   * YouTube cut, but nothing square — and the alternatives were making one at a time or
   * paying for all three.
   *
   * Starts on whatever is being previewed, and drops a shape once it exists, so the button
   * never offers to remake something.
   */
  const [picked, setPicked] = useState<ReadonlySet<string>>(() => new Set([shape]))
  useEffect(() => {
    setPicked((was) => {
      const next = new Set([...was].filter(remake))
      if (!next.size && remake(shape)) next.add(shape)
      return next
    })
  }, [formats, shape])

  //: Shapes the creator has ticked or unticked on this visit: their cards stay put, so a
  //: card does not vanish from under the pointer the moment its tick comes off.
  const [touched, setTouched] = useState<ReadonlySet<string>>(() => new Set())
  const toggle = (id: string) => {
    setTouched((was) => new Set(was).add(id))
    setPicked((was) => {
      const next = new Set(was)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }
  /*
   * The shapes worth a card: the ones made or being made, the one on screen, and any ticked
   * to make — a ticked shape that dropped out of the list was a charge nobody could see.
   * There are seven shapes and nobody wants seven cards of "not made"; the rest are one press
   * away, under "more shapes", for the creator who wants a square cut as well.
   */
  const [more, setMore] = useState(false)
  const worth = SHAPES.filter(
    (f) =>
      (formats[f.id] ?? 'idle') !== 'idle' ||
      f.id === shape ||
      picked.has(f.id) ||
      touched.has(f.id),
  )
  const listed = more ? SHAPES : worth
  const idle = listed.filter((f) => remake(f.id))
  //: Whether the creator has chosen a shape themselves. Once they have, nothing moves them —
  //: and an export counts as choosing.
  const [chose, setChose] = useState(() => Boolean(s.exportShape))
  useEffect(() => {
    /*
     * Only until they pick one.
     *
     * This used to re-run whenever any render landed, so switching to YouTube while it was
     * still rendering bounced the creator straight back to whichever shape had finished — and
     * the download button then offered "tall" while they were looking at the wide one.
     */
    if (!chose && formats[shape] !== 'ready' && formats[shape] !== 'stale' && ready[0])
      setShape(ready[0].id)
  }, [ready.length, chose]) // eslint-disable-line react-hooks/exhaustive-deps

  /** The finished file for an aspect, if there is one: one URL to watch, one to save. */
  const fileFor = (aspect: string) => {
    //: The newest render of this shape only. While it is being made there is no file to show:
    //: offering the one before it was presenting an older video as the export in progress.
    const row = s.renders.find((r) => r.aspect === aspect)
    if (!row || row.status !== 'ready' || !row.asset_id) return null
    //: Named after the video — its title, as in the header — and, for any shape but the
    //: footage's own, the shape too, so a 9:16 and a 16:9 export do not save over each
    //: other. "lumina-5baadf" is what the creator finds in their downloads folder otherwise.
    const name = aspect === 'original' ? s.project : `${s.project} ${aspect.replace(':', 'x')}`
    return {
      id: row.asset_id,
      watch: assetUrl(row.asset_id),
      save: downloadUrl(row.asset_id, name),
      name: `${name}.mp4`,
    }
  }

  const state: Format = formats[shape] ?? 'idle'
  const file = fileFor(shape)
  //: The finished video from where it is stored — near the viewer, when that is object
  //: storage — so seeking it does not first go the long way to the API for a redirect.
  const watchLink = useMediaLinkState(file?.id)
  const watch = watchLink.link?.url ?? file?.watch
  /*
   * A player that failed: asked for a fresh link once by itself — a signed link left open in
   * a tab for hours has simply expired — and after that said, with a button to try again.
   * Counted per file, so switching shape starts over.
   */
  const [watchFails, setWatchFails] = useState<{ id: string; n: number } | null>(null)
  const fails = watchFails && watchFails.id === file?.id ? watchFails.n : 0
  const watchFailed = () => {
    if (!file) return
    if (fails === 0) watchLink.retry()
    setWatchFails({ id: file.id, n: fails + 1 })
  }
  //: The ghost frame behind "not made yet" is decoration: if it will not load it goes away.
  const [ghostGone, setGhostGone] = useState(false)
  //: How far the newest render of a shape is, 0-100; null while it waits for a worker.
  const progressOf = (aspect: string) =>
    s.renders.find((r) => r.aspect === aspect)?.progress ?? null
  const done = progressOf(shape)
  //: A file exists but it predates the latest edits: the editor shows something it does not.
  const stale = state === 'stale'

  const meta = SHAPES.find((f) => f.id === shape) ?? SHAPES[1]!
  const [natural, setNatural] = useState<number | null>(null)
  //: What the finished file turned out to be, read off the player: the line under Download.
  const [measured, setMeasured] = useState<{ id: string; w: number; h: number; t: number } | null>(
    null,
  )
  const size = measured && measured.id === file?.id ? measured : null
  //: The one ticked shape, when exactly one is — so the button can name what it will make
  //: rather than say "Make 1".
  const only = SHAPES.find((f) => picked.has(f.id)) ?? meta
  //: The reason the worker left on a render that stopped, when it left one.
  const failure = s.renders.find((r) => r.aspect === shape)?.error

  /*
   * The column's first sentence says where the shape on screen stands, so the one thing to do
   * next is never a matter of reading the buttons to find out.
   */
  const each = `Each shape is ${price} credits.`
  const [heading, lede] =
    file && stale
      ? [
          'Your edits are newer.',
          'This file was made before your latest edits, so it does not show them. Make it again, or download it as it is.',
        ]
      : file
        ? ['It’s ready.', `Download it, or make the same video in another shape. ${each}`]
        : state === 'working'
          ? [
              'Making it.',
              `The ${shapeWord(meta.id)} video is being put together. You can leave this page while it is.`,
            ]
          : state === 'failed'
            ? ['That one did not finish.', `Make it again, or try another shape. ${each}`]
            : ['Not made yet.', `Tick the shapes you want, then make them. ${each}`]

  /** What a shape's card says about it, beside its name. */
  const stateWord = (st: Format, id: string) => {
    const pct = progressOf(id)
    return st === 'working'
      ? pct != null
        ? `Rendering ${pct}%`
        : 'Rendering'
      : st === 'stale'
        ? 'Out of date'
        : st === 'failed'
          ? 'Did not finish'
          : st === 'ready'
            ? 'Ready'
            : 'Not made'
  }

  /** The Make button's words: what it will make, and what that costs. */
  const makeLabel =
    picked.size === 1 && state === 'failed' && picked.has(shape)
      ? `Try again · ${price} credits`
      : picked.size === 1
        ? `Make the ${shapeWord(only.id)} video · ${price} credits`
        : `Make ${picked.size} · ${picked.size * price} credits`

  return (
    <View full>
      {/*
       * The same strip as the editor's, in the header where the editor has it — so going
       * from editing to the exported video and back, it stays put. It is where the last
       * stages run, so it reports live work here.
       */}
      <HeaderPipeline s={s} />

      <div className="xp">
        <section className="xp-stage" aria-label="Your video">
          {/* The shape's ratio on the box that measures the frame, so a phone can size the box
              to the frame rather than leave a wide video floating in a tall one. */}
          <div
            className="xp-fit"
            style={{ ['--ratio' as string]: meta.ratio ?? natural ?? 16 / 9 }}
          >
            <div className="xp-frame" data-shape={shape}>
              {file ? (
                // `key` on the source: without it React keeps the same element across a shape
                // switch and the browser goes on playing the old file.
                <>
                  <video
                    //: And on the failures, so a retry is a new element that loads again
                    //: even when the fresh link is the same address as the last.
                    key={`${file.id}:${fails}`}
                    src={watch}
                    controls
                    playsInline
                    preload="metadata"
                    //: An original-shape file is whatever shape the footage was: the file says.
                    onLoadedMetadata={(e) => {
                      const v = e.currentTarget
                      if (v.videoWidth && v.videoHeight) {
                        setNatural(v.videoWidth / v.videoHeight)
                        setMeasured({
                          id: file.id,
                          w: v.videoWidth,
                          h: v.videoHeight,
                          t: Number.isFinite(v.duration) ? v.duration : 0,
                        })
                      }
                    }}
                    onError={watchFailed}
                  />
                  {fails > 1 ? (
                    <div className="xp-over" role="alert">
                      <b>The video did not load</b>
                      <small>The file is still there to download.</small>
                      <button
                        type="button"
                        className="btn sm"
                        onClick={() => {
                          setWatchFails({ id: file.id, n: 1 })
                          watchLink.retry()
                        }}
                      >
                        <IconRefresh size={15} />
                        Reload video
                      </button>
                    </div>
                  ) : null}
                  {stale ? (
                    //: Over the old file, so nobody mistakes it for the one they edited.
                    <span className="xp-stale">
                      <i aria-hidden="true" />
                      Made before your latest edits
                    </span>
                  ) : null}
                </>
              ) : (
                <>
                  {/*
                   * Behind every state without a file: the first frame of the creator's own
                   * video, cropped exactly as the export will crop it — so "not made yet"
                   * also answers what the video looks like in this shape. Dimmed, because
                   * it is the input, not the output.
                   */}
                  {s.sourceVideo && !ghostGone ? (
                    <video
                      className="xp-ghost"
                      src={`${s.sourceVideo}#t=0.1`}
                      preload="metadata"
                      muted
                      playsInline
                      aria-hidden="true"
                      onError={() => setGhostGone(true)}
                    />
                  ) : null}
                  {state === 'working' ? (
                    <div className="xp-over" data-tone="working">
                      {done != null ? (
                        <span className="xp-pct">{done}%</span>
                      ) : (
                        <IconRefresh size={26} className="xp-spin" />
                      )}
                      {/* How far along, from the workers. Minutes with no sign of life is the
                          state people close the tab during. */}
                      <span
                        className="xp-bar"
                        role="progressbar"
                        aria-label="Export progress"
                        aria-valuemin={0}
                        aria-valuemax={100}
                        aria-valuenow={done ?? 0}
                        data-waiting={done == null}
                      >
                        <i style={{ width: `${done ?? 0}%` }} />
                      </span>
                      <b>{stepOf(done)}</b>
                      <small>Rendering the {shapeWord(meta.id)} video</small>
                    </div>
                  ) : state === 'failed' ? (
                    <div className="xp-over" data-tone="failed">
                      <span className="xp-bang" aria-hidden="true">
                        !
                      </span>
                      <b>That render did not finish</b>
                      {/* The reason the worker left on it, when it left one. */}
                      <small>
                        {failure ?? 'Something went wrong on our side. Make it again below.'}
                      </small>
                    </div>
                  ) : (
                    <div className="xp-over" data-tone="idle">
                      <b>Not made yet</b>
                      <small>
                        {meta.name} · {s.scenes.length} captions burnt in
                      </small>
                    </div>
                  )}
                </>
              )}
            </div>
          </div>

          {/* Under the video: what to do with it. The balance is in the header's pill. */}
          <div className="xp-under">
            {file && stale ? (
              /* Make it again first: it is what the edits were for. The older file can still
                 be downloaded as it is, beside it. The shape on screen — the one whose old
                 file is showing — not whatever was ticked before: it made the wide one while
                 the tall one was out of date. */
              <div className="xp-buttons">
                <button className="btn primary" onClick={() => s.render([shape])}>
                  <IconSpark size={18} />
                  Make it again · {price} credits
                </button>
                <SaveButton file={file} title="The older file, made before your latest edits">
                  Download the older one
                </SaveButton>
              </div>
            ) : file ? (
              <>
                {/* A plain link, not a scripted save: the browser's own download is more
                    reliable than anything JavaScript does with a blob, and it works on a
                    long-press too. The server sends `content-disposition: attachment`, which
                    is what stops the tab navigating away to the video — the `download`
                    attribute cannot, because the API is a different origin from the app. */}
                <div className="xp-buttons">
                  <SaveButton
                    file={file}
                    primary
                    title={`Download the ${shapeWord(meta.id)} video`}
                  >
                    Download
                  </SaveButton>
                  <span className="xp-spec">
                    MP4
                    {size ? (
                      <>
                        {' '}
                        · {size.w} × {size.h}
                        {size.t ? <> · {clock(size.t)}</> : null}
                      </>
                    ) : null}
                  </span>
                </div>
                {/* What is left, and the way to get it — a count on its own is an
                    observation, not an offer. Ticking the cards is the other way. */}
                {picked.size ? (
                  <p className="xp-note">
                    <button className="linky" onClick={() => s.render([...picked])}>
                      Make {picked.size === 1 ? 'the other one' : `${picked.size} more`} ·{' '}
                      {picked.size * price} credits
                    </button>
                  </p>
                ) : null}
              </>
            ) : state === 'working' ? (
              <>
                <p className="xp-note">
                  You can close this tab. We&rsquo;ll tell you when it&rsquo;s ready.
                </p>
                {/* Other shapes ticked while this one renders can start now; they do not wait
                    on this one. */}
                {picked.size ? (
                  <button className="btn" onClick={() => s.render([...picked])}>
                    <IconSpark size={18} />
                    {makeLabel}
                  </button>
                ) : null}
              </>
            ) : (
              <>
                {/*
                 * What the button makes is what is ticked.
                 *
                 * It used to make every unmade shape whenever more than one was pending, so
                 * a creator who had picked YouTube and wanted only that was charged for three.
                 */}
                <div className="xp-buttons">
                  <button
                    className="btn primary"
                    disabled={!picked.size}
                    onClick={() => s.render([...picked])}
                  >
                    <IconSpark size={18} />
                    {picked.size ? makeLabel : 'Tick a shape to make'}
                  </button>
                </div>
                <p className="xp-note">
                  <span>
                    Close the tab once it starts if you like — we&rsquo;ll tell you when
                    it&rsquo;s done.
                  </span>
                  {idle.length > 1 ? (
                    <button
                      className="linky"
                      onClick={() =>
                        setPicked(
                          picked.size === idle.length
                            ? new Set([shape])
                            : new Set(idle.map((f) => f.id)),
                        )
                      }
                    >
                      {picked.size === idle.length ? 'Just this one' : `All ${idle.length}`}
                    </button>
                  ) : null}
                </p>
              </>
            )}

            {/*
             * Why nothing happened.
             *
             * The button fired a mutation and never looked at the answer, so a refusal — no
             * credits, a plan with nothing to show — left the screen exactly as it was. A
             * creator pressing a button that visibly does nothing has no way to tell a slow
             * render from a broken one.
             */}
            {s.renderError ? (
              <p className="xp-error" role="alert">
                <span>{s.renderError}</span>
                {/* A price not met has one way forward, so it is offered beside the reason. */}
                {s.renderShort ? (
                  <button className="btn sm" onClick={() => s.go('credits')}>
                    Get credits
                  </button>
                ) : null}
              </p>
            ) : null}
          </div>
        </section>

        {/*
         * Beside the video: where it stands, the shapes, and what goes with the post. The
         * player keeps the window's height; this column scrolls on its own.
         */}
        <aside className="xp-side" aria-label="Shapes and posting">
          <div className="xp-head">
            <h1>{heading}</h1>
            <p>{lede}</p>
          </div>

          {/*
           * Named by look and ratio — one file goes to several apps, so naming it after one of
           * them was a guess. Each card carries its own state, so the list doubles as the
           * render controls — there is no separate list to keep in sync with the player.
           */}
          <section className="xp-shapes" aria-label="Shapes">
            <div role="tablist" aria-label="Shape" aria-orientation="vertical">
              {listed.map((f) => {
                const st: Format = formats[f.id] ?? 'idle'
                const pct = progressOf(f.id)
                return (
                  <div
                    key={f.id}
                    className="xp-shape"
                    data-current={f.id === shape}
                    data-state={st}
                  >
                    {/*
                     * Two controls, not one.
                     *
                     * Looking at a shape and choosing to make it are different decisions — you
                     * check the square crop precisely to decide you do *not* want it. Folding
                     * them together would mean previewing a shape signed you up to pay for it.
                     */}
                    <button
                      type="button"
                      role="tab"
                      className="xp-shape-hit"
                      aria-selected={f.id === shape}
                      onClick={() => {
                        setShape(f.id)
                        setChose(true)
                      }}
                    >
                      <span className="xp-glyph" aria-hidden="true">
                        <i style={{ width: f.w * 1.15, height: f.h * 1.15 }} />
                      </span>
                      <span className="xp-shape-name">
                        <b>{titleOf(f)}</b>
                        <small>{f.where}</small>
                      </span>
                      {st !== 'idle' ? (
                        <span className="xp-state" data-state={st}>
                          {st === 'working' ? <i aria-hidden="true" /> : null}
                          {stateWord(st, f.id)}
                        </span>
                      ) : null}
                    </button>

                    {/* Only where there is something to make: a finished shape has nothing to
                        tick, and a box that does nothing is worse than no box. */}
                    {remake(f.id) ? (
                      <label
                        className="xp-make"
                        title={`Tick to make the ${shapeWord(f.id)} video with the next Make`}
                      >
                        <input
                          type="checkbox"
                          checked={picked.has(f.id)}
                          onChange={() => toggle(f.id)}
                          aria-label={`Make the ${shapeWord(f.id)} video`}
                        />
                        <span className="xp-tick" aria-hidden="true">
                          {picked.has(f.id) ? <IconCheck size={11} /> : null}
                        </span>
                        Make · <span className="xp-num">{price}</span>
                      </label>
                    ) : null}

                    {st === 'working' ? (
                      <span className="xp-shape-bar" aria-hidden="true">
                        <i style={{ width: `${pct ?? 0}%` }} />
                      </span>
                    ) : null}
                  </div>
                )
              })}
            </div>
            {more || worth.length < SHAPES.length ? (
              <button type="button" className="xp-more" onClick={() => setMore(!more)}>
                {more ? 'Fewer shapes' : `${SHAPES.length - worth.length} more shapes`}
              </button>
            ) : null}
          </section>

          <PostCopy s={s} />

          <button type="button" className="xp-another" onClick={() => s.go('start')}>
            Make another video →
          </button>
        </aside>
      </div>
    </View>
  )
}

/**
 * The caption that goes in the upload box.
 *
 * A different artefact from the captions burned into the video, and one that genuinely
 * differs per destination: TikTok's copy is searched, so it rewards length and keywords;
 * Reels weights three-second retention over description, so a long caption there is wasted
 * work. Writing one caption and pasting it three places is the mistake this prevents.
 */
function PostCopy({ s }: { s: Studio }) {
  const [dest, setDest] = useState(DESTINATIONS[0]!.id)
  const [copied, setCopied] = useState(false)

  const [round, setRound] = useState(0)
  /*
   * Written from what the viewer reads, in the language they read it in: the words burnt in,
   * as the render chooses them. It was each line as spoken, in the channel's language — so
   * a Chinese video dubbed into Burmese got its caption written from the Chinese transcript.
   * One line each, so a line with no full stop of its own still reads as a sentence.
   */
  const shown = s.captionLanguages[0] ?? s.planLanguage
  const heard = s.sourceLanguage ?? s.planLanguage
  const script = s.scenes
    .map((x) =>
      shown === heard ? x.caption || x.line : x.translations[shown] || x.caption || x.line,
    )
    .join('\n')
  //: What else says what the video is: the text laid over it, and what was done to it.
  const langs = useLanguages()
  const nameOf = (code: string) => langs.data?.find((l) => l.code === code)?.english ?? code
  const texts = s.textLayers.map((l) => l.text ?? '').filter((t) => t.trim())
  const kind =
    s.recipe === 'dub'
      ? `dubbed into ${nameOf(s.planLanguage)}${s.sourceLanguage && s.sourceLanguage !== s.planLanguage ? ` from ${nameOf(s.sourceLanguage)}` : ''}`
      : s.recipe === 'recap'
        ? `the creator's own video, with a recap spoken over it in ${nameOf(s.planLanguage)}`
        : s.recipe === 'subtitle_only'
        ? `the creator's own video, subtitled in ${nameOf(shown)}`
        : s.recipe === 'narrate'
          ? 'pictures and clips narrated by a voice-over'
          : s.recipe === 'clip_long_video'
            ? 'a clip cut from a longer video'
            : 'an explainer'
  const copy = usePostCopy(s.project, script, shown, round, { texts, kind })

  const posts = copy.data ?? []
  const post = posts.find((x) => x.platform === dest) ?? posts[0]
  const meta = DESTINATIONS.find((x) => x.id === dest) ?? DESTINATIONS[0]!

  // Against the platform's own limit, which the API returns alongside the text — the ceiling
  // differs by an order of magnitude between Shorts and TikTok, and a hardcoded number here
  // would be wrong for two of the three.
  const len = post?.text.length ?? 0
  const limit = post?.limit ?? meta.limit
  const [lo, hi] = meta.ideal
  const verdict =
    len < lo ? 'Short for this platform' : len > hi ? 'Longer than ideal' : 'Good length'
  const tone = len < lo || len > hi ? '' : 'good'

  return (
    <section className="card xp-post" aria-label="Caption to post with it">
      {/* The title and the three places on one line, as the redesign drew it; the places go
          under the title when the column is too narrow for both. */}
      <div className="xp-post-head">
        <h2>Caption to post with it</h2>
        <div className="xp-seg" role="group" aria-label="Where it goes">
          {DESTINATIONS.map((x) => (
            <button
              key={x.id}
              type="button"
              aria-pressed={x.id === dest}
              //: The last word is the one people say — Reels, Shorts — and the full name is
              //: still what a screen reader hears.
              aria-label={x.name}
              title={x.name}
              onClick={() => {
                setDest(x.id)
                setCopied(false)
              }}
            >
              {x.name.split(' ').pop()}
            </button>
          ))}
        </div>
      </div>

      <p className="xp-post-text" aria-live="polite">
        {copy.isLoading ? (
          <span className="xp-post-wait">Writing it…</span>
        ) : copy.isError ? (
          //: The server's own sentence — "rejected this server's key", "unavailable" — not a
          //: blank that reads as though there were nothing to say.
          <span className="xp-post-wait">
            {messageOf(copy.error, 'Could not write it right now. Try again shortly.')}
          </span>
        ) : post ? (
          <>
            {post.text}
            {post.hashtags.length ? (
              <>
                {' '}
                <span className="xp-hashtags">{post.hashtags.join(' ')}</span>
              </>
            ) : null}
          </>
        ) : (
          <span className="xp-post-wait">Nothing to write about yet.</span>
        )}
      </p>

      {/* The length on one line; the buttons at the right, under it when there is no room. */}
      <div className="xp-post-foot">
        <span className="xp-len" data-tone={tone || undefined}>
          <span className="xp-num">
            {len} / {limit}
          </span>{' '}
          · {verdict}
        </span>
        <span className="xp-post-buttons">
          {/* Another draft of the same video, when this one does not land. */}
          <button
            className="btn quiet sm"
            disabled={copy.isFetching || !script.trim()}
            onClick={() => {
              setRound((r) => r + 1)
              setCopied(false)
            }}
          >
            {copy.isFetching ? 'Writing…' : 'Write another'}
          </button>
          <button
            className="btn sm"
            disabled={!post}
            title={`Copy the caption and hashtags for ${meta.name}`}
            onClick={() => {
              if (!post) return
              void navigator.clipboard?.writeText(`${post.text}\n\n${post.hashtags.join(' ')}`)
              setCopied(true)
            }}
          >
            {copied ? <IconCheck size={15} /> : null}
            {copied ? 'Copied' : 'Copy'}
          </button>
        </span>
      </div>
    </section>
  )
}

/**
 * Download, faster: the file in parallel parts, with how far it has got.
 *
 * Still a real link underneath — a long-press, a right-click "save link" goes through the
 * browser's own download. A plain click takes the fast path when it can, and when it cannot
 * hands over to the browser with a link asked for just now.
 *
 * Not the link the page was drawn with. That one is the API's, carried by a cookie, and once
 * the session or the file had gone, sending the tab to it replaced the Studio with a page of
 * JSON. A fresh link is checked before it is handed over; when even that cannot be had, the
 * button says the download did not finish rather than doing something worse.
 */
function SaveButton({
  file,
  primary = false,
  title,
  children,
}: {
  file: { id: string; watch: string; save: string; name: string }
  primary?: boolean
  title?: string
  children: ReactNode
}) {
  const [got, setGot] = useState<number | null>(null)
  const [failed, setFailed] = useState(false)

  const save = async () => {
    try {
      const link = await mediaLink(file.id)
      await fastDownload(link, file.name, (n, total) => setGot(Math.floor((n / total) * 100)))
      return
    } catch {
      //: The fast path is only an improvement; the browser's own download is next.
    }
    try {
      //: Named for saving, so the server answers with `content-disposition: attachment` and
      //: the browser saves it where it is rather than opening it in this tab.
      const fresh = await mediaLink(file.id, file.name.replace(/\.mp4$/i, ''))
      if (!fresh.direct) {
        //: The API's own file, behind the session: asked for one byte first, so a refusal is
        //: said here instead of being what the tab navigates to.
        const token = currentToken()
        const probe = await fetch(fresh.url, {
          credentials: 'include',
          headers: { Range: 'bytes=0-0', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        })
        void probe.body?.cancel()
        if (!probe.ok) throw new Error(`answered ${probe.status}`)
      }
      const a = document.createElement('a')
      a.href = fresh.url
      a.download = file.name
      a.rel = 'noopener'
      document.body.appendChild(a)
      a.click()
      a.remove()
    } catch {
      setFailed(true)
    }
  }

  const click = (e: MouseEvent<HTMLAnchorElement>) => {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
    e.preventDefault()
    if (got !== null) return
    setFailed(false)
    setGot(0)
    void save().finally(() => setGot(null))
  }
  return (
    <span className="dl-save">
      <a
        className={`btn${primary ? ' primary' : ''}${got !== null ? ' saving' : ''}`}
        href={file.save}
        title={title}
        onClick={click}
        style={got !== null ? ({ '--got': `${got}%` } as CSSProperties) : undefined}
      >
        <IconDownload size={19} />
        {got !== null ? `Downloading ${got}%` : children}
      </a>
      {failed ? <small role="alert">The download did not finish. Try again.</small> : null}
    </span>
  )
}
