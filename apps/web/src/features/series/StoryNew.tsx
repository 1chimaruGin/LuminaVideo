/**
 * Create → Story (`research/ui/story_mock.html`, approved 8 Nov 2026): a story whose characters talk,
 * each in their own voice, drawn in a look the creator picks — never real-looking people.
 *
 * The kind of story, one line of what happens (or the creator's own script), up to four characters
 * (who they are, man or woman, and a voice, or one chosen for them), a narrator or none, the look,
 * the length and the language. Then it is written straight away — a story is fiction, so nothing
 * is looked up — and made in the same steps as every episode: script, storyboard, video.
 */
import { useState } from 'react'

import { messageOf, shortfallOf } from '../../api/errors'
import { useSeriesPrices, useStartEpisode } from '../../api/queries'
import { IconBack } from '../../ui/icons'
import { ToldFields, useTold } from './told'
import { VoicePick } from '../voice/voices'

const KINDS: [string, string][] = [
  ['drama', 'Drama'],
  ['funny', 'Funny'],
  ['love', 'Love'],
  ['horror', 'Horror'],
  ['mystery', 'Mystery'],
  ['lesson', 'Life lesson'],
  ['folk', 'Folk & faith'],
  ['bedtime', 'Bedtime'],
]

/** Drawn looks only (the creator's ruling on the first sketch). */
const LOOKS: { id: string; name: string; pic: string }[] = [
  { id: 'cozy', name: 'Cozy cartoon', pic: '/series/who/cozy.webp' },
  { id: 'caveman', name: 'Caveman', pic: '/series/who/caveman.webp' },
  { id: 'painted', name: 'Painted', pic: '/series/oneday.webp' },
  { id: 'anime', name: 'Anime', pic: '/generate/anime_market.jpg' },
  { id: 'clay', name: '3D clay', pic: '/series/looks/clay.jpg' },
  { id: 'water', name: 'Watercolour', pic: '/series/looks/water.jpg' },
  { id: 'beanie', name: 'Red Beanie', pic: '/series/who/beanie.webp' },
]

const IDEAS: Record<string, string> = {
  drama: 'A son forgets his mother’s birthday — she pretends she forgot it too',
  funny: 'A caveman tries to impress the girl he likes with fire — she already has a lighter',
  love: 'Two strangers keep taking the same last seat on the morning bus',
  horror:
    'The new flat is perfect, except the neighbour knocks at 3 a.m. — and there is no neighbour',
  mystery: 'Every morning one shoe is missing from the doorstep, never the same one',
  lesson: 'A boy spends his whole first salary in one night, and his grandmother says nothing',
  folk: 'A monkey and a crocodile make a deal at the river',
  bedtime: 'A little cloud is afraid of raining on anyone',
}

type Character = {
  name: string
  description: string
  sex: 'male' | 'female' | 'other'
  voice: string
}
const BLANK: Character = { name: '', description: '', sex: 'other', voice: '' }

export function StoryNew({ onBack, onOpen }: { onBack: () => void; onOpen: (id: string) => void }) {
  const prices = useSeriesPrices()
  const begin = useStartEpisode()
  const t = useTold({})
  const [kind, setKind] = useState('funny')
  const [mode, setMode] = useState<'topic' | 'script'>('topic')
  const [idea, setIdea] = useState('')
  const [script, setScript] = useState('')
  const [cast, setCast] = useState<Character[]>([
    { ...BLANK, sex: 'male' },
    { ...BLANK, sex: 'female' },
  ])
  const [narrator, setNarrator] = useState(true)
  const [look, setLook] = useState('cozy')
  const [seconds, setSeconds] = useState(60)
  const named = cast.filter((c) => c.name.trim())
  const mine = mode === 'script'
  const missing = mine
    ? script.trim().split(/\s+/).length < 5
      ? 'Paste your script'
      : null
    : idea.trim().length < 3
      ? 'Say what happens'
      : !named.length
        ? 'Name at least one character'
        : !t.told.voice
          ? 'Pick a voice'
          : null
  const set = (k: number, c: Partial<Character>) =>
    setCast(cast.map((x, j) => (j === k ? { ...x, ...c } : x)))
  const go = () => {
    if (missing || begin.isPending) return
    begin.mutate(
      {
        format: 'story',
        topic: mine ? idea.trim() : idea.trim(),
        script: mine ? script : '',
        kind,
        characters: named.map((c) => ({
          name: c.name.trim(),
          description: c.description.trim(),
          sex: c.sex,
          voice: c.voice,
        })),
        narrator: narrator || mine,
        look,
        seconds,
        motion: 'stills',
        language: t.told.language,
        voice: t.told.voice ?? '',
        subtitles: t.told.subtitles,
      },
      { onSuccess: (made) => onOpen(made.id) },
    )
  }
  const short = shortfallOf(begin.error)
  return (
    <div className="sr sr-new st">
      <button type="button" className="sr-back" onClick={onBack}>
        <IconBack />
        Create
      </button>
      <span className="sr-eyebrow">Story</span>
      <h1 className="sr-h1">What happens in your story?</h1>
      <p className="sr-lede">
        One line is enough, or paste your own script. Your characters talk, each in their own voice,
        drawn in the look you pick.
      </p>

      <div className="sr-new-grid">
        <div className="sr-new-main">
          <h3 className="st-h">Kind</h3>
          <div className="chips" role="radiogroup" aria-label="Kind of story">
            {KINDS.map(([id, name]) => (
              <button
                key={id}
                type="button"
                className="ui-chip"
                role="radio"
                aria-checked={kind === id}
                aria-pressed={kind === id}
                onClick={() => setKind(id)}
              >
                {name}
              </button>
            ))}
          </div>

          <h3 className="st-h">
            The idea
            <span className="chips st-mode" role="radiogroup" aria-label="Who writes it">
              {(
                [
                  ['topic', 'Lumina writes it'],
                  ['script', 'Use my script'],
                ] as const
              ).map(([k, label]) => (
                <button
                  key={k}
                  type="button"
                  className="ui-chip"
                  role="radio"
                  aria-checked={mode === k}
                  aria-pressed={mode === k}
                  onClick={() => setMode(k)}
                >
                  {label}
                </button>
              ))}
            </span>
          </h3>
          {mine ? (
            <>
              <label className="sr-field">
                <input
                  value={idea}
                  maxLength={200}
                  placeholder="Its title"
                  aria-label="Title"
                  onChange={(ev) => setIdea(ev.target.value)}
                />
              </label>
              <label className="sr-field">
                <textarea
                  className="sr-script"
                  value={script}
                  maxLength={6000}
                  rows={10}
                  placeholder={
                    'Grug: Ula. Look. I made… fire.\nUla: That’s nice. I made it last week.'
                  }
                  aria-label="Your script"
                  onChange={(ev) => setScript(ev.target.value)}
                />
              </label>
            </>
          ) : (
            <label className="sr-ask">
              <input
                value={idea}
                maxLength={200}
                autoFocus
                placeholder={IDEAS[kind]}
                aria-label="What happens"
                onChange={(ev) => setIdea(ev.target.value)}
                onKeyDown={(ev) => ev.key === 'Enter' && go()}
              />
            </label>
          )}

          <h3 className="st-h">
            Characters<small>up to 4 · each with their own voice</small>
          </h3>
          <div className="st-cast">
            {cast.map((c, k) => (
              <div key={k} className="st-who">
                <input
                  className="st-name"
                  value={c.name}
                  maxLength={40}
                  placeholder={k === 0 ? 'Name, e.g. Grug' : 'Name'}
                  aria-label={`Character ${k + 1} name`}
                  onChange={(ev) => set(k, { name: ev.target.value })}
                />
                <input
                  value={c.description}
                  maxLength={300}
                  placeholder="Who they are, e.g. proud caveman, a little slow"
                  aria-label={`Character ${k + 1}, who they are`}
                  onChange={(ev) => set(k, { description: ev.target.value })}
                />
                <div className="st-row">
                  <span className="chips" role="radiogroup" aria-label="Their voice is">
                    {(
                      [
                        ['male', 'Man'],
                        ['female', 'Woman'],
                        ['other', 'Other'],
                      ] as const
                    ).map(([id, label]) => (
                      <button
                        key={id}
                        type="button"
                        className="ui-chip"
                        role="radio"
                        aria-checked={c.sex === id}
                        aria-pressed={c.sex === id}
                        onClick={() => set(k, { sex: id, voice: '' })}
                      >
                        {label}
                      </button>
                    ))}
                  </span>
                  {cast.length > 1 ? (
                    <button
                      type="button"
                      className="sr-linkish"
                      onClick={() => setCast(cast.filter((_, j) => j !== k))}
                    >
                      Remove
                    </button>
                  ) : null}
                </div>
                <div className="st-voice">
                  <VoicePick
                    voices={t.voices.filter((v) => c.sex === 'other' || v.gender === c.sex)}
                    value={c.voice || null}
                    language={t.told.language}
                    onPick={(id) => set(k, { voice: id })}
                  />
                  {c.voice ? null : <small>Chosen for them if you leave it</small>}
                </div>
              </div>
            ))}
            {cast.length < 4 ? (
              <button type="button" className="st-add" onClick={() => setCast([...cast, BLANK])}>
                <b>+</b>Add a character
              </button>
            ) : null}
          </div>
          <h3 className="st-h">
            Language<small>the narrator’s voice; the characters’ are above</small>
          </h3>
          <ToldFields t={t} />
          <button
            type="button"
            role="switch"
            aria-checked={narrator}
            className="st-narr"
            onClick={() => setNarrator(!narrator)}
          >
            <i aria-hidden="true" />A narrator too, for the parts nobody says aloud, in the voice
            above
          </button>

          <h3 className="st-h">Look</h3>
          <div className="st-looks" role="radiogroup" aria-label="Look">
            {LOOKS.map((l) => (
              <button
                key={l.id}
                type="button"
                role="radio"
                aria-checked={look === l.id}
                onClick={() => setLook(l.id)}
              >
                <img src={l.pic} alt="" />
                {l.name}
              </button>
            ))}
          </div>
        </div>

        <aside className="sr-side">
          <div className="sr-side-pic">
            <img src={LOOKS.find((l) => l.id === look)?.pic} alt="" />
            <span>Story</span>
          </div>
          <h3>New story</h3>
          <div className="sr-topic">{idea.trim() || 'Nothing yet'}</div>
          <div className="tk-f">
            <span className="tk-l">Length</span>
            <div className="chips" role="radiogroup" aria-label="Length">
              {[30, 60, 90].map((n) => (
                <button
                  key={n}
                  type="button"
                  className="ui-chip"
                  role="radio"
                  aria-checked={seconds === n}
                  aria-pressed={seconds === n}
                  onClick={() => setSeconds(n)}
                >
                  {n} s
                </button>
              ))}
            </div>
          </div>
          {begin.error ? (
            <p className="tk-problem" role="alert">
              {short
                ? `This needs ${short.needed} credits and you have ${short.available}.`
                : messageOf(begin.error)}
            </p>
          ) : null}
          <small className="sr-cost">
            {missing ??
              (prices.data
                ? `Script · ${prices.data.write} credits now · each step after says its price`
                : '')}
          </small>
          <button
            type="button"
            className="ui-go"
            disabled={Boolean(missing) || begin.isPending}
            onClick={go}
          >
            {begin.isPending ? 'Starting…' : 'Write the story'}
          </button>
        </aside>
      </div>
    </div>
  )
}
