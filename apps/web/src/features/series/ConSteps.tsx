/**
 * The Long Con's steps after its facts (`lumina.execution.stages.longcon`):
 *
 *   Script      the plan (the room, how the story is shown, the cast, the one thing it follows),
 *               then the dialogue as it is heard: the believers say the myth, the Boss answers;
 *               his story in short shots with their labels and stamps, the rookies cutting in
 *   Storyboard  a picture for every shot of his story, checked against its words; any drawn again
 *   Video       everyone in their own voice, the room's score and the subtitles, then the video
 */
import { useState } from 'react'

import type { EpisodeOut } from '@lumina/client'

import { assetUrl } from '../../api/client'
import { messageOf, shortfallOf } from '../../api/errors'
import { useEpisodeStep, useMakeEpisode, useRecipeStep, useSeriesPrices } from '../../api/queries'

type Who = 'boss' | 'koala' | 'capybara' | 'panda' | 'madame' | 'auntie'
type Line = { who: Who; say: string; pose?: string; tone?: string }
type Item = { say: string; pic?: string; label?: string; stamp?: string; who?: Who; pose?: string }
type Video = {
  title: string
  hook: Line[]
  story: Item[]
  outro: Line[]
  pictures: Record<string, string>
  problems?: string[]
}
type Show = { room?: string; device?: string; cast?: Who[]; thread?: string; insight?: string }

/** Who each one is, as the creator reads them, and their colour on the page. */
export const CAST: Record<Who, { name: string; colour: string }> = {
  boss: { name: 'The Boss', colour: '#e6c58a' },
  koala: { name: 'Koala', colour: '#9ec1ff' },
  capybara: { name: 'Capybara', colour: '#c9b18f' },
  panda: { name: 'Panda', colour: '#e2e2e2' },
  madame: { name: 'Madame', colour: '#d7a6ff' },
  auntie: { name: 'Auntie Hen', colour: '#ffb38a' },
}
const ROOM: Record<string, string> = {
  office: 'The Boss’s office at night',
  gym: 'The boxing gym after hours',
  mill: 'The review mill',
  store: 'The department store after hours',
  exchange: 'The brokerage office',
  kitchen: 'Auntie Hen’s kitchen',
  parlour: 'The beauty parlour after hours',
  diner: 'The all-night diner',
}
const DEVICE: Record<string, string> = {
  board: 'evidence photos on his board',
  chalk: 'chalk drawings on the blackboard',
  slides: 'slides on the projector',
  tags: 'giant price tags',
  tv: 'the big console television',
  cards: 'old recipe cards',
  mirror: 'the vanity mirror',
  table: 'napkin sketches on the table',
}

const video = (e: EpisodeOut) => ((e.film ?? {}) as { video?: Video }).video
const show = (e: EpisodeOut) => ((e.character ?? {}) as { show?: Show }).show ?? {}

/** A Long Con episode: made in its own steps. */
export function isLongCon(e: EpisodeOut): boolean {
  return e.format === 'long_con'
}

function Problem({ error }: { error: unknown }) {
  if (!error) return null
  const short = shortfallOf(error)
  return (
    <p className="tk-problem" role="alert">
      {short
        ? `This step needs ${short.needed} credits and you have ${short.available}.`
        : messageOf(error)}
    </p>
  )
}

function Speaker({ who }: { who: Who }) {
  const c = CAST[who] ?? { name: who, colour: '#fff' }
  return (
    <b className="cn-who" style={{ color: c.colour }}>
      {c.name}
    </b>
  )
}

function Said({ line, where }: { line: Line; where?: string }) {
  return (
    <li className="cn-line" data-boss={line.who === 'boss' || undefined}>
      <Speaker who={line.who} />
      <p>
        {line.say}
        {where ? <small>{where}</small> : null}
      </p>
    </li>
  )
}

export function ConScript({ e }: { e: EpisodeOut }) {
  const prices = useSeriesPrices()
  const step = useEpisodeStep(e.id)
  const draw = useRecipeStep(e.id)
  const v = video(e)
  const s = show(e)
  if (!v) return <p className="tk-problem">This script could not be read. Write it again.</p>
  let shot = 0
  return (
    <div className="rc cn">
      <header className="rc-head">
        <h2>{v.title}</h2>
        <p>
          {ROOM[s.room ?? ''] ?? s.room}, the story told on {DEVICE[s.device ?? ''] ?? s.device}.
          The believers say the myth; only the Boss knows. Read it as a viewer would, then the
          storyboard is drawn.
        </p>
      </header>
      {e.problem ? <p className="tk-problem">{e.problem}</p> : null}
      <div className="cn-plan">
        <span>
          <b>Cast</b>
          {(s.cast ?? []).map((w) => CAST[w]?.name ?? w).join(', ')}
        </span>
        {s.thread ? (
          <span>
            <b>The one thing it follows</b>
            {s.thread}
          </span>
        ) : null}
        {s.insight ? (
          <span>
            <b>What the viewer keeps</b>
            {s.insight}
          </span>
        ) : null}
      </div>
      {v.problems?.length ? (
        <div className="cn-notes" role="note">
          <b>Still not quite to the show’s rules</b>
          <ul>
            {v.problems.slice(0, 6).map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </div>
      ) : null}
      <h3 className="cn-part">The hook</h3>
      <ol className="cn-lines">
        {v.hook.map((l, k) => (
          <Said key={k} line={l} />
        ))}
      </ol>
      <h3 className="cn-part">The Boss’s story</h3>
      <ol className="cn-lines">
        {v.story.map((it, k) =>
          it.pic ? (
            <li key={k} className="cn-shot">
              <span className="rc-n">{++shot}</span>
              <p>
                {it.say}
                {it.label || it.stamp ? (
                  <small>
                    {it.label ? <em>{it.label}</em> : null}
                    {it.stamp ? <strong>{it.stamp}</strong> : null}
                  </small>
                ) : null}
              </p>
            </li>
          ) : (
            <Said key={k} line={{ who: it.who ?? 'koala', say: it.say }} where="cuts in" />
          ),
        )}
      </ol>
      <h3 className="cn-part">The end</h3>
      <ol className="cn-lines">
        {v.outro.map((l, k) => (
          <Said key={k} line={l} />
        ))}
      </ol>
      <Problem error={draw.error ?? step.error} />
      <footer className="rc-foot">
        <span className="tk-cost">
          {prices.data
            ? `The storyboard · ${prices.data.long_con_board} credits for ${shot} pictures`
            : ''}
        </span>
        <span className="sr-acts">
          <button
            type="button"
            className="ui-chip"
            disabled={step.isPending}
            onClick={() => step.mutate('write')}
          >
            Write again
          </button>
          <button
            type="button"
            className="ui-go"
            disabled={draw.isPending}
            onClick={() => draw.mutate({ step: 'board' })}
          >
            {draw.isPending ? 'Starting…' : 'Draw the storyboard'}
          </button>
        </span>
      </footer>
    </div>
  )
}

type Check = { ok?: boolean; why?: string; redrawn?: boolean }

export function ConBoard({ e }: { e: EpisodeOut }) {
  const prices = useSeriesPrices()
  const ask = useRecipeStep(e.id)
  const v = video(e)
  const files = (e.files ?? {}) as Record<string, string>
  const checks = (e.board ?? []) as Check[]
  const shots = (v?.story ?? []).filter((x) => x.pic)
  const [open, setOpen] = useState<number | null>(null)
  const [change, setChange] = useState('')
  const again = checks.filter((c) => c?.redrawn).length
  return (
    <div className="rc cn">
      <header className="rc-head">
        <h2>{shots.length} pictures for the Boss’s story</h2>
        <p>
          Each was checked against its words{again ? `; ${again} were drawn again` : ''}. Change
          any; then everyone is recorded in their own voice.
        </p>
      </header>
      {e.problem ? <p className="tk-problem">{e.problem}</p> : null}
      <ol className="rc-board cn-board">
        {shots.map((s, k) => {
          const id = files[`baked_${s.pic}`] ?? files[`pic_${s.pic}`]
          return (
            <li key={k} data-again={checks[k]?.ok === false || undefined}>
              <span className="rc-pic9 cn-pic">
                {id ? <img src={assetUrl(id)} alt="" loading="lazy" /> : null}
                <b>{k + 1}</b>
                {s.stamp ? <i>{s.stamp}</i> : null}
              </span>
              <p>{s.say}</p>
              {s.label ? <small>{s.label}</small> : null}
              {open === k ? (
                <div className="rc-change">
                  <input
                    value={change}
                    autoFocus
                    maxLength={300}
                    placeholder="What to change, e.g. “the bottle is on the table”"
                    onChange={(ev) => setChange(ev.target.value)}
                  />
                  <button
                    type="button"
                    className="ui-go"
                    disabled={ask.isPending}
                    onClick={() =>
                      ask.mutate(
                        { step: 'redraw', shot: k, body: { change } },
                        {
                          onSuccess: () => {
                            setOpen(null)
                            setChange('')
                          },
                        },
                      )
                    }
                  >
                    Draw again{prices.data ? ` · ${prices.data.redraw}` : ''}
                  </button>
                </div>
              ) : (
                <button type="button" className="ui-chip" onClick={() => setOpen(k)}>
                  Redraw
                </button>
              )}
            </li>
          )
        })}
      </ol>
      <Problem error={ask.error} />
      <footer className="rc-foot">
        <span className="tk-cost" />
        <span className="sr-acts">
          <button
            type="button"
            className="ui-go"
            disabled={ask.isPending}
            onClick={() => ask.mutate({ step: 'animate' })}
          >
            {ask.isPending ? 'Starting…' : 'The pictures are right'}
          </button>
        </span>
      </footer>
    </div>
  )
}

/** The pictures are approved: the voices, score and video, one press. */
export function ConMake({ e }: { e: EpisodeOut }) {
  const prices = useSeriesPrices()
  const make = useMakeEpisode(e.id)
  const cast = show(e).cast ?? []
  return (
    <div className="rc cn">
      <header className="rc-head">
        <h2>Voices and video</h2>
        <p>
          {cast.map((w) => CAST[w]?.name ?? w).join(', ')}, each in their own voice; the room’s
          score under them; then the video, about three minutes.
        </p>
      </header>
      {e.problem ? <p className="tk-problem">{e.problem}</p> : null}
      <Problem error={make.error} />
      <footer className="rc-foot">
        <span className="tk-cost">
          {prices.data ? `Voices and video · ${prices.data.long_con_make} credits` : ''}
        </span>
        <span className="sr-acts">
          <button
            type="button"
            className="ui-go"
            disabled={make.isPending}
            onClick={() => make.mutate({ voice: e.voice || 'boss' })}
          >
            {make.isPending ? 'Starting…' : 'Make the video'}
          </button>
        </span>
      </footer>
    </div>
  )
}
