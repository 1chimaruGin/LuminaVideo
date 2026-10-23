/**
 * The story, before it is drawn — and after.
 *
 * Lumina has written (or taken) the lines and read who recurs in them. Before a credit is
 * spent, this screen shows all of it: each line, who is in it, and the exact price, with one
 * button. A line can be fixed here, a cast member left out or given the creator's own photo.
 * Once drawn, the same screen is the Story step: the lines, who is in them, and the way back
 * to Edit.
 */
import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'

import { assetUrl } from '../../api/client'
import { messageOf, shortfallOf } from '../../api/errors'
import { keys, useDraw, useDrawPrice, useEditLibraryItem, useUpload } from '../../api/queries'
import type { VideoQuality } from '../../api/queries'
import type { CastPlanOut } from '@lumina/client'
import type { Scene } from '../data'
import type { Studio } from '../live'
import { HeaderAction, View } from '../Shell'
import { IconPlus } from '../icons'
import { Seg } from './Generate'

/** `0:42`. */
function clock(ms: number): string {
  const total = Math.max(0, Math.round(ms / 1000))
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
}

export function Story({ s }: { s: Studio }) {
  const scenes = s.scenes
  const awaiting = s.awaitDraw
  const [skip, setSkip] = useState<string[]>([])
  const [quality, setQuality] = useState<VideoQuality>('standard')
  const price = useDrawPrice(s.projectId, skip, awaiting, quality)
  const draw = useDraw(s.projectId)
  const short = shortfallOf(draw.error)
  const total = scenes.reduce((t, x) => t + x.durationMs, 0)
  const planned = s.castPlan
  const drawnCast = s.cast
  const index = new Map(scenes.map((x, i) => [x.id, i + 1]))
  //: An explainer: its facts were looked up, and where they came from is shown instead of a
  //: cast; each line is filmed rather than drawn.
  const explained = s.tool === 'explainer'

  return (
    <View>
      <HeaderAction>
        {awaiting ? null : (
          <button className="btn primary sm" onClick={() => s.go('board')}>
            Edit
          </button>
        )}
      </HeaderAction>
      <div className="st">
        <div className="st-head">
          <h1>
            {explained
              ? awaiting
                ? 'Your explainer'
                : 'The explainer'
              : awaiting
                ? 'Your story'
                : 'The story'}
          </h1>
          <p>
            {scenes.length} scenes · {clock(total)}
            {awaiting
              ? explained
                ? ' · Read it through, then make it. Nothing is spent until you press the button.'
                : ' · Read it through, then draw it. Nothing is spent until you press the button.'
              : ' · Change a line here; in Edit, "New take" draws its scene again.'}
          </p>
        </div>
        <div className="st-grid">
          <section className="st-lines" aria-label="The lines">
            {scenes.map((x, i) => (
              <Line key={x.id} n={i + 1} scene={x} onSave={(v) => s.setLine(x.id, v)} />
            ))}
          </section>
          <aside className="st-side">
            {explained ? (
              <>
                <h2>Where the facts come from</h2>
                <p className="st-hint">
                  Looked up before a word was written; the lines say only what these confirm.
                </p>
                <ul className="st-sources">
                  {s.sources.map((site) => (
                    <li key={site}>{site}</li>
                  ))}
                </ul>
              </>
            ) : (
              <h2>Who's in it</h2>
            )}
            {explained ? null : awaiting ? (
              planned.length ? (
                <>
                  <p className="st-hint">
                    Each is drawn once, then drawn the same in every scene they are in.
                  </p>
                  {planned.map((m) => (
                    <Planned
                      key={m.item_id}
                      s={s}
                      member={m}
                      index={index}
                      out={skip.includes(m.item_id)}
                      onToggle={() =>
                        setSkip((now) =>
                          now.includes(m.item_id)
                            ? now.filter((x) => x !== m.item_id)
                            : [...now, m.item_id],
                        )
                      }
                    />
                  ))}
                </>
              ) : (
                <p className="st-hint">
                  Nobody recurs in this story, so every scene is drawn on its own.
                </p>
              )
            ) : drawnCast.length ? (
              drawnCast.map((m) => (
                <div key={m.id} className="st-member">
                  <span className={`st-face${m.kind === 'place' ? ' place' : ''}`}>
                    <img src={assetUrl(m.face_asset_id)} alt="" />
                  </span>
                  <span>
                    <b>{m.name}</b>
                    <small>
                      Scenes{' '}
                      {(m.scene_ids ?? [])
                        .map((id) => index.get(id))
                        .filter(Boolean)
                        .join(' · ')}
                    </small>
                  </span>
                </div>
              ))
            ) : (
              <p className="st-hint">Every scene was drawn on its own.</p>
            )}

            {awaiting ? (
              <div className="st-price">
                {price.data ? (
                  <>
                    <dl>
                      {price.data.shots ? (
                        <div>
                          <dt>
                            {price.data.shots} real moving{' '}
                            {price.data.shots === 1 ? 'shot' : 'shots'}, 5 seconds each
                          </dt>
                        </div>
                      ) : null}
                      {price.data.cast ? (
                        <div>
                          <dt>
                            {price.data.cast} {price.data.cast === 1 ? 'character' : 'characters'},
                            drawn once
                          </dt>
                        </div>
                      ) : null}
                      {price.data.cast_scenes ? (
                        <div>
                          <dt>
                            {price.data.cast_scenes}{' '}
                            {price.data.cast_scenes === 1 ? 'scene' : 'scenes'} drawn from them
                          </dt>
                        </div>
                      ) : null}
                      {price.data.scenes ? (
                        <div>
                          <dt>
                            {price.data.scenes} {price.data.scenes === 1 ? 'scene' : 'scenes'} drawn
                            from the words
                          </dt>
                        </div>
                      ) : null}
                      {price.data.voice ? (
                        <div>
                          <dt>The voice</dt>
                        </div>
                      ) : null}
                      {price.data.music ? (
                        <div>
                          <dt>Music made for it</dt>
                        </div>
                      ) : null}
                    </dl>
                    {price.data.shots ? (
                      <div className="st-quality">
                        <Seg
                          label="Quality"
                          value={quality}
                          onChange={setQuality}
                          options={
                            [
                              ['standard', 'Standard'],
                              ['premium', 'Premium'],
                            ] as const
                          }
                        />
                        <small>
                          {quality === 'premium'
                            ? 'Finer detail and brighter light · about three minutes'
                            : 'Cinematic film look · about a minute'}
                        </small>
                      </div>
                    ) : null}
                    <button
                      type="button"
                      className="btn primary st-go"
                      disabled={draw.isPending || price.isFetching}
                      onClick={() =>
                        draw.mutate({ skip, quality }, { onSuccess: () => s.go('board') })
                      }
                    >
                      {draw.isPending
                        ? 'Starting…'
                        : `${explained ? 'Make it' : 'Draw it'} · ${price.data.total} credits`}
                    </button>
                    <p className="st-hint">
                      {explained && quality === 'premium'
                        ? 'About three minutes.'
                        : 'About a minute.'}{' '}
                      You can close this tab.
                    </p>
                  </>
                ) : (
                  <p className="st-hint">{price.error ? messageOf(price.error) : 'Pricing…'}</p>
                )}
                {short ? (
                  <p className="st-short" role="alert">
                    <span>
                      {short.short_by} credits short — you have {short.available}.
                    </span>
                    <button type="button" className="btn sm" onClick={() => s.go('credits')}>
                      Get credits
                    </button>
                  </p>
                ) : draw.error ? (
                  <p className="mk-err">{messageOf(draw.error)}</p>
                ) : null}
              </div>
            ) : null}
          </aside>
        </div>
      </div>
    </View>
  )
}

/** One line, edited in place and saved when the box is left. */
function Line({ n, scene, onSave }: { n: number; scene: Scene; onSave: (v: string) => void }) {
  const [text, setText] = useState(scene.line)
  useEffect(() => setText(scene.line), [scene.line])
  return (
    <label className="st-line">
      <span className="st-n">{String(n).padStart(2, '0')}</span>
      <textarea
        value={text}
        rows={2}
        onChange={(e) => setText(e.target.value)}
        onBlur={() => {
          if (text.trim() && text !== scene.line) onSave(text.trim())
        }}
        aria-label={`Line ${n}`}
      />
      <small>{(scene.durationMs / 1000).toFixed(1)} s</small>
    </label>
  )
}

/** A cast member Lumina found: drawn from their words, or from the creator's own photo. */
function Planned({
  s,
  member,
  index,
  out,
  onToggle,
}: {
  s: Studio
  member: CastPlanOut
  index: Map<string, number>
  out: boolean
  onToggle: () => void
}) {
  const qc = useQueryClient()
  const upload = useUpload()
  const edit = useEditLibraryItem()
  const usePhoto = async (file: File | undefined) => {
    if (!file) return
    try {
      const up = await upload.mutateAsync(file)
      await edit.mutateAsync({ id: member.item_id, body: { photo_asset_id: up.asset_id } })
      void qc.invalidateQueries({ queryKey: keys.plan(s.projectId ?? '') })
    } catch {
      /* said below */
    }
  }
  const where = (member.scene_ids ?? []).map((id) => index.get(id)).filter(Boolean)
  return (
    <div className={`st-member${out ? ' out' : ''}`}>
      <span className={`st-face${member.kind === 'place' ? ' place' : ''}`}>
        {member.face_asset_id ? (
          <img src={assetUrl(member.face_asset_id)} alt="" />
        ) : (
          <i>{member.name.slice(0, 1)}</i>
        )}
      </span>
      <span className="st-member-text">
        <b>{member.name}</b>
        <small>{out ? 'Left out — drawn from words' : `Scenes ${where.join(' · ')}`}</small>
        <span className="st-member-acts">
          <label className="st-act">
            {upload.isPending || edit.isPending
              ? 'Adding…'
              : member.face_asset_id
                ? 'Change photo'
                : 'Use my photo'}
            <input
              type="file"
              accept="image/*"
              hidden
              onChange={(e) => void usePhoto(e.target.files?.[0])}
            />
          </label>
          <button type="button" className="st-act" onClick={onToggle}>
            {out ? (
              <>
                <IconPlus size={11} /> Put back
              </>
            ) : (
              'Leave out'
            )}
          </button>
        </span>
        {upload.error || edit.error ? (
          <small className="mk-err">{messageOf(upload.error ?? edit.error)}</small>
        ) : null}
      </span>
    </div>
  )
}
