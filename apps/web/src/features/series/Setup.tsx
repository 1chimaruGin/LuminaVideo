/**
 * Set up a show (`research/ui/app` #setup): done once — its name, who "you" is (and so the look
 * of every picture), its voice and its languages. Every episode made in it starts from these, so
 * the creator brings only the topic. The same page changes a show later; episodes already made
 * keep what they were made with.
 *
 * It can start from something already made — a pilot, a sample, one of the creator's episodes —
 * and then copies everything but the topic.
 */
import { useState } from 'react'

import type { EpisodeOut, FormatOut, ShowOut } from '@lumina/client'

import { messageOf } from '../../api/errors'
import {
  useDeleteShow,
  useEditShow,
  useEpisode,
  useNewShow,
  useSeriesFormats,
  useShows,
} from '../../api/queries'
import type { Studio } from '../../app/live'
import { IconBack } from '../../ui/icons'
import { PILOT } from './pilots'
import { ToldFields, useTold } from './told'
import {
  characterIn,
  isKind,
  STICK,
  whoMissing,
  WhoPick,
  whoOf,
  useWhoPicture,
  type Who,
} from './who'

export function Setup({
  s,
  format,
  edit,
  like,
  who,
  onBack,
  onCreated,
}: {
  s: Studio
  format: string
  /** The show being changed, by id. */
  edit?: string | null
  /** The episode it starts from: everything but the topic is copied. */
  like?: string | null
  /** A ready-made "you" to start from (a sample in that look). */
  who?: string | null
  onBack: () => void
  /** Created or saved: the show's first (or next) episode is made from here. */
  onCreated: (show: ShowOut) => void
}) {
  const formats = useSeriesFormats()
  const shows = useShows()
  const likeEp = useEpisode(like ?? null)
  const show = edit ? (shows.data?.find((x) => x.id === edit) ?? null) : null
  const f =
    formats.data?.find((x) => x.id === (show?.format ?? likeEp.data?.format ?? format)) ??
    formats.data?.find((x) => x.ready)
  const waiting =
    !formats.data || (edit && !shows.data) || (like && !likeEp.data && !likeEp.isError)
  if (waiting || !f)
    return (
      <div className="sr">
        <div className="sr-wait">
          {formats.isError
            ? messageOf(formats.error)
            : edit && shows.data
              ? 'No such show.'
              : 'Opening…'}
        </div>
      </div>
    )
  if (edit && !show)
    return (
      <div className="sr">
        <div className="sr-wait">That show is gone.</div>
      </div>
    )
  const from = show ?? likeEp.data ?? null
  return (
    <Form
      //: Its fields start from what it was loaded with; a different start is a fresh form.
      key={`${edit ?? ''}${like ?? ''}${who ?? ''}${f.id}`}
      s={s}
      f={f}
      show={show}
      from={from}
      who={isKind(who) ? { ...STICK, kind: who } : null}
      onBack={onBack}
      onCreated={onCreated}
    />
  )
}

function Form({
  s,
  f,
  show,
  from,
  who,
  onBack,
  onCreated,
}: {
  s: Studio
  f: FormatOut
  show: ShowOut | null
  from: ShowOut | EpisodeOut | null
  who: Who | null
  onBack: () => void
  onCreated: (show: ShowOut) => void
}) {
  const make = useNewShow()
  const save = useEditShow(show?.id ?? '')
  const remove = useDeleteShow()
  const [name, setName] = useState(show?.name ?? '')
  const [you, setYou] = useState<Who>(who ?? (from ? whoOf(from.character) : STICK))
  //: How much of each episode moves: animated and still pictures together unless chosen.
  const [motion, setMotion] = useState<'all' | 'some' | 'stills'>(
    ((show ?? from) as { motion?: 'all' | 'some' | 'stills' } | null)?.motion ?? 'some',
  )
  const t = useTold(
    from
      ? { language: from.language, voice: from.voice || null, subtitles: from.subtitles ?? null }
      : {},
    s.language,
  )
  const [sure, setSure] = useState(false)
  const picture = useWhoPicture(you)
  //: A show made like a sample keeps its own look and cast: who "you" is was set with it.
  const sampled = show?.format === 'recipe'
  //: Origins and One Day As… draw whoever each topic needs, in their own look.
  const fixed = f.who === false
  const missing = !name.trim()
    ? 'Name your show'
    : ((sampled || fixed ? null : whoMissing(you)) ?? (t.told.voice ? null : 'Pick a voice'))
  const busy = make.isPending || save.isPending
  const go = () => {
    if (missing || busy) return
    const body = {
      name: name.trim(),
      ...(sampled ? {} : { character: characterIn(you) }),
      motion,
      language: t.told.language,
      voice: t.told.voice ?? '',
      subtitles: t.told.subtitles,
    }
    if (show)
      save.mutate({ ...body, no_subtitles: !body.subtitles }, { onSuccess: (x) => onCreated(x) })
    else
      make.mutate(
        { ...body, format: f.id as 'survive' | 'origins' | 'one_day' },
        { onSuccess: (x) => onCreated(x) },
      )
  }
  //: A format with no pilot yet ("Your own story") shows "you" instead.
  const pilot = PILOT[f.id]
  const film = (fixed || you.kind === 'stick' || !picture) && pilot
  return (
    <div className="sr sr-su">
      <button type="button" className="sr-back" onClick={onBack}>
        <IconBack />
        Create
      </button>
      <span className="sr-eyebrow">{f.name}</span>
      <h1 className="sr-h1">{show ? show.name : 'Set up your show'}</h1>
      <p className="sr-lede">
        {show
          ? 'Changes here are for its next episodes. The ones already made keep theirs.'
          : fixed
            ? 'You do this once. Every episode after it keeps this voice and the format’s look — all you bring is the topic.'
            : `You do this once. Every episode after it keeps this character, this voice and this look — all you bring is the ${f.id === 'story' ? 'script' : 'topic'}.`}
      </p>

      <div className="sr-su-grid">
        <div className="sr-prev">
          <div className="sr-prev-v">
            {film ? (
              <video
                src={`/series/${pilot}.mp4?v=2`}
                poster={`/series/${pilot}.webp`}
                muted
                loop
                playsInline
                autoPlay
                aria-hidden="true"
              />
            ) : !picture ? (
              <p className="sr-prev-words">
                {you.description.trim() || 'Someone you describe'}
                <small>
                  Drawn from your words
                  {you.kind === 'custom'
                    ? `, as ${{ cozy: 'a Cozy cartoon', water: 'a watercolour storybook', clay: '3D clay' }[you.style]}`
                    : ''}
                </small>
              </p>
            ) : (
              <img src={picture} alt="" />
            )}
          </div>
          <small>
            {film ? `The ${f.name} pilot, made with Lumina` : '“You” in every picture of this show'}
          </small>
        </div>

        <div className="sr-steps">
          <section className="sr-step">
            <h3>
              <span className="sr-n">1</span>Name your show
            </h3>
            <label className="sr-field">
              <input
                value={name}
                maxLength={80}
                autoFocus={!show}
                placeholder={`e.g. ${f.name}`}
                aria-label="Show name"
                onChange={(ev) => setName(ev.target.value)}
              />
            </label>
          </section>
          {sampled || fixed ? null : (
            <section className="sr-step">
              <h3>
                <span className="sr-n">2</span>Who is &ldquo;you&rdquo;?
                <small>Every picture is drawn in their look</small>
              </h3>
              <WhoPick value={you} onChange={setYou} />
            </section>
          )}
          <section className="sr-step">
            <h3>
              <span className="sr-n">{sampled || fixed ? 2 : 3}</span>How much moves
              <small>Moving costs more; you pick the engine on each storyboard</small>
            </h3>
            <div className="chips">
              {(
                [
                  ['some', 'Animated + still pictures'],
                  ['all', 'Every shot moves'],
                  ['stills', 'Pictures only'],
                ] as const
              ).map(([k, label]) => (
                <button
                  key={k}
                  type="button"
                  className="ui-chip"
                  aria-pressed={motion === k}
                  onClick={() => setMotion(k)}
                >
                  {label}
                </button>
              ))}
            </div>
          </section>
          <section className="sr-step">
            <h3>
              <span className="sr-n">{sampled || fixed ? 3 : 4}</span>Voice and languages
              <small>Change it for one episode at its script</small>
            </h3>
            <ToldFields t={t} />
          </section>
          {make.error || save.error || remove.error ? (
            <p className="tk-problem" role="alert">
              {messageOf(make.error ?? save.error ?? remove.error)}
            </p>
          ) : null}
          <div className="sr-foot">
            <p>
              {missing ??
                (show ? 'Saved for its next episodes.' : 'Next: pick a topic for episode 1.')}
            </p>
            {show ? (
              <button
                type="button"
                className="ui-chip sr-danger"
                disabled={remove.isPending}
                onClick={() =>
                  sure ? remove.mutate(show.id, { onSuccess: onBack }) : setSure(true)
                }
              >
                {sure ? 'Delete it — its episodes stay' : 'Delete show'}
              </button>
            ) : null}
            <button type="button" className="ui-chip" onClick={onBack}>
              Cancel
            </button>
            <button
              type="button"
              className="ui-go"
              disabled={Boolean(missing) || busy}
              onClick={go}
            >
              {busy ? 'Saving…' : show ? 'Save' : 'Create series'}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
