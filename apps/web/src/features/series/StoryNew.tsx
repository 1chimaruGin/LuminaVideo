/**
 * Create → Story (`research/ui/story_mock.html`, approved 8 Nov 2026): a story whose characters talk,
 * drawn in a look the creator picks — never real-looking people.
 *
 * The kind of story, one line of what happens (or the creator's own script), up to four characters
 * (who they are, man or woman), a narrator or none, the look, still pictures or a mix with a few
 * moving, the length and the language. One voice tells it all — characters too — unless the
 * creator asks for each character's own (8 Nov 2026: "One voice is default"). Then it is written straight away — a story is fiction, so nothing
 * is looked up — and made in the same steps as every episode: script, storyboard, video.
 */
import { useState } from 'react'

import { assetUrl } from '../../api/client'
import { messageOf, shortfallOf } from '../../api/errors'
import { useLibrary, useNewShow, useSeriesPrices, useStartEpisode } from '../../api/queries'
import { IconBack } from '../../ui/icons'
import { ToldFields, useTold } from './told'
import { VoicePick } from '../voice/voices'
import type { Place } from './Series'

const LONG_CON = 'long_con'

const KINDS: [string, string][] = [
  ['drama', 'Drama'],
  ['funny', 'Funny'],
  ['love', 'Love'],
  ['horror', 'Horror'],
  ['mystery', 'Mystery'],
  ['lesson', 'Life lesson'],
  ['folk', 'Folk & faith'],
  ['bedtime', 'Bedtime'],
  ['joke', 'Joke'],
  //: Its own steps — facts checked, the Boss and the cast, a crime-drama look — so picking it
  //: opens The Long Con instead of this form (8 Nov 2026: "The Long Con should be inside story").
  [LONG_CON, 'The Long Con'],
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

/** How the pictures move: all still with camera moves, or the moments that matter moving. */
const MOTIONS: ['stills' | 'some', string, string][] = [
  ['stills', 'Stills', 'Still pictures with slow camera moves'],
  ['some', 'Mix', 'Stills, and the moments that matter move'],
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
  joke: 'Its title, e.g. The Genie',
}

type Character = {
  name: string
  description: string
  sex: 'male' | 'female' | 'other'
  voice: string
  /** A character of the creator's Library, drawn from its own picture. */
  item: string | null
}
const BLANK: Character = { name: '', description: '', sex: 'other', voice: '', item: null }

export function StoryNew({
  onBack,
  onOpen,
  go: goTo,
  kind: startKind,
}: {
  onBack: () => void
  onOpen: (id: string) => void
  go: (p: Place) => void
  /** The genre picked on Create, if one was. */
  kind?: string
}) {
  const prices = useSeriesPrices()
  const begin = useStartEpisode()
  const newShow = useNewShow()
  const library = useLibrary()
  //: Library characters that are drawn, to pick from.
  const drawn = (library.data ?? []).filter((x) => x.kind === 'person' && x.views.some(Boolean))
  const [picking, setPicking] = useState<number | null>(null)
  const [series, setSeries] = useState(false)
  const [seriesName, setSeriesName] = useState('')
  const t = useTold({})
  const [kind, setKind] = useState(KINDS.some(([id]) => id === startKind) ? startKind! : 'funny')
  const [mode, setMode] = useState<'topic' | 'script'>('topic')
  const [idea, setIdea] = useState('')
  const [script, setScript] = useState('')
  //: Joke: the joke itself, as the creator pastes it; Lumina tells it, the punchline last.
  const [joke, setJoke] = useState('')
  const isJoke = kind === 'joke'
  const [cast, setCast] = useState<Character[]>([
    { ...BLANK, sex: 'male' },
    { ...BLANK, sex: 'female' },
  ])
  const [narrator, setNarrator] = useState(true)
  const [look, setLook] = useState('cozy')
  const [motion, setMotion] = useState<'stills' | 'some'>('stills')
  //: Off: the voice below tells it all, characters too. On: each character speaks in their own.
  const [ownVoices, setOwnVoices] = useState(false)
  const [seconds, setSeconds] = useState(60)
  const named = cast.filter((c) => c.name.trim())
  const mine = mode === 'script'
  const missing = mine
    ? script.trim().split(/\s+/).length < 5
      ? 'Paste your script'
      : null
    : isJoke && joke.trim().split(/\s+/).length < 8
      ? 'Paste the joke'
      : idea.trim().length < 3
        ? isJoke
          ? 'Give it a title'
          : 'Say what happens'
        : !named.length && !isJoke
          ? 'Name at least one character'
          : !t.told.voice
            ? 'Pick a voice'
            : series && !seriesName.trim()
              ? 'Name your series'
              : null
  const set = (k: number, c: Partial<Character>) =>
    setCast(cast.map((x, j) => (j === k ? { ...x, ...c } : x)))
  const characters = named.map((c) => ({
    name: c.name.trim(),
    description: c.description.trim(),
    sex: c.sex,
    voice: ownVoices ? c.voice : '',
    library_item_id: c.item,
  }))
  const told = {
    language: t.told.language,
    voice: t.told.voice ?? '',
    subtitles: t.told.subtitles,
  }
  const start = (showId: string | null) =>
    begin.mutate(
      {
        format: 'story',
        topic: idea.trim(),
        script: mine ? script : '',
        kind,
        joke: isJoke ? joke.trim() : '',
        characters: showId ? [] : characters,
        narrator: narrator || mine,
        look,
        seconds,
        motion,
        own_voices: ownVoices,
        show_id: showId,
        ...told,
      },
      { onSuccess: (made) => onOpen(made.id) },
    )
  const go = () => {
    if (missing || begin.isPending || newShow.isPending) return
    if (!series) return start(null)
    //: Made a series: the characters, voices and look are the series', the same every episode.
    newShow.mutate(
      {
        name: seriesName.trim(),
        format: 'story',
        kind,
        characters,
        narrator: narrator || mine,
        story_look: look,
        seconds,
        motion,
        own_voices: ownVoices,
        ...told,
      },
      { onSuccess: (show) => start(show.id) },
    )
  }
  const short = shortfallOf(begin.error ?? newShow.error)
  return (
    <div className="sr sr-new st">
      <button type="button" className="sr-back" onClick={onBack}>
        <IconBack />
        Create
      </button>
      <span className="sr-eyebrow">Story</span>
      <h1 className="sr-h1">What happens in your story?</h1>
      <p className="sr-lede">
        One line is enough, or paste your own script. Your characters talk, all in the one voice you
        pick, drawn in the look you pick.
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

          {kind === LONG_CON ? (
            <LongCon
              onOne={() => goTo({ new: 'own', format: LONG_CON })}
              onSeries={() => goTo({ setup: LONG_CON })}
            />
          ) : (
            <>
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
              ) : isJoke ? (
                <>
                  <label className="sr-field">
                    <input
                      value={idea}
                      maxLength={200}
                      placeholder={IDEAS.joke}
                      aria-label="Title"
                      onChange={(ev) => setIdea(ev.target.value)}
                    />
                  </label>
                  <label className="sr-field">
                    <textarea
                      className="sr-script"
                      value={joke}
                      maxLength={3000}
                      rows={8}
                      placeholder="Paste the joke as you'd tell it. Lumina tells it as a short story, the punchline last."
                      aria-label="The joke"
                      onChange={(ev) => setJoke(ev.target.value)}
                    />
                  </label>
                  <p className="tk-note">
                    Characters are optional for a joke: Lumina draws whoever it has.
                  </p>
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
                Characters<small>up to 4</small>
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
                    {c.item ? (
                      <div className="st-lib-on">
                        <img
                          src={assetUrl(
                            drawn.find((x) => x.id === c.item)?.views.find(Boolean) ?? '',
                          )}
                          alt=""
                        />
                        <small>Drawn from your Library</small>
                        <button
                          type="button"
                          className="sr-linkish"
                          onClick={() => set(k, { item: null })}
                        >
                          Remove
                        </button>
                      </div>
                    ) : drawn.length ? (
                      <button
                        type="button"
                        className="sr-linkish"
                        onClick={() => setPicking(picking === k ? null : k)}
                      >
                        {picking === k ? 'Close your Library' : 'From your Library'}
                      </button>
                    ) : null}
                    {picking === k ? (
                      <div className="sr-cast">
                        {drawn.map((x) => (
                          <button
                            key={x.id}
                            type="button"
                            onClick={() => {
                              set(k, {
                                item: x.id,
                                name: c.name || x.name,
                                description: c.description || x.description,
                              })
                              setPicking(null)
                            }}
                          >
                            <span>
                              {x.views[0] ? <img src={assetUrl(x.views[0])} alt="" /> : null}
                            </span>
                            <small>{x.name}</small>
                          </button>
                        ))}
                      </div>
                    ) : null}
                    <div className="st-row">
                      <span className="chips" role="radiogroup" aria-label="They are">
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
                    {ownVoices ? (
                      <div className="st-voice">
                        <VoicePick
                          voices={t.voices.filter((v) => c.sex === 'other' || v.gender === c.sex)}
                          value={c.voice || null}
                          language={t.told.language}
                          onPick={(id) => set(k, { voice: id })}
                        />
                        {c.voice ? null : <small>Chosen for them if you leave it</small>}
                      </div>
                    ) : null}
                  </div>
                ))}
                {cast.length < 4 ? (
                  <button
                    type="button"
                    className="st-add"
                    onClick={() => setCast([...cast, BLANK])}
                  >
                    <b>+</b>Add a character
                  </button>
                ) : null}
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={ownVoices}
                className="st-narr"
                onClick={() => setOwnVoices(!ownVoices)}
              >
                <i aria-hidden="true" />
                Each character speaks in their own voice
              </button>
              <h3 className="st-h">
                Language
                <small>
                  {ownVoices
                    ? 'the narrator’s voice; the characters’ are above'
                    : 'one voice tells it all'}
                </small>
              </h3>
              <ToldFields t={t} />
              <button
                type="button"
                role="switch"
                aria-checked={narrator}
                className="st-narr"
                onClick={() => setNarrator(!narrator)}
              >
                <i aria-hidden="true" />A narrator too, for the parts nobody says aloud, in the
                voice above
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
            </>
          )}
        </div>

        {kind === LONG_CON ? null : (
          <aside className="sr-side">
            <div className="sr-side-pic">
              <img src={LOOKS.find((l) => l.id === look)?.pic} alt="" />
              <span>Story</span>
            </div>
            <h3>New story</h3>
            <div className="sr-topic">{idea.trim() || 'Nothing yet'}</div>
            <div className="tk-f">
              <span className="tk-l">Pictures</span>
              <div className="chips" role="radiogroup" aria-label="Pictures">
                {MOTIONS.map(([id, name, line]) => (
                  <button
                    key={id}
                    type="button"
                    className="ui-chip"
                    role="radio"
                    title={line}
                    aria-checked={motion === id}
                    aria-pressed={motion === id}
                    onClick={() => setMotion(id)}
                  >
                    {name}
                  </button>
                ))}
              </div>
              <small className="tk-note">{MOTIONS.find(([id]) => id === motion)?.[2]}</small>
            </div>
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
            {begin.error || newShow.error ? (
              <p className="tk-problem" role="alert">
                {short
                  ? `This needs ${short.needed} credits and you have ${short.available}.`
                  : messageOf(begin.error ?? newShow.error)}
              </p>
            ) : null}
            <button
              type="button"
              role="switch"
              aria-checked={series}
              className="st-narr"
              onClick={() => setSeries(!series)}
            >
              <i aria-hidden="true" />
              Make it a series: the same characters, voices and look every episode
            </button>
            {series ? (
              <label className="sr-field">
                <input
                  value={seriesName}
                  maxLength={80}
                  placeholder="Name your series"
                  aria-label="Series name"
                  onChange={(ev) => setSeriesName(ev.target.value)}
                />
              </label>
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
              {begin.isPending || newShow.isPending ? 'Starting…' : 'Write the story'}
            </button>
          </aside>
        )}
      </div>
    </div>
  )
}

/** The Long Con, picked as the kind of story: what it is, its pilot, and how to start one. */
function LongCon({ onOne, onSeries }: { onOne: () => void; onSeries: () => void }) {
  return (
    <section className="st-con" aria-label="The Long Con">
      <video src="/series/longcon.mp4" poster="/series/longcon.webp" controls playsInline />
      <div>
        <h3>The Long Con</h3>
        <p>
          A crime drama about an everyday con: the Boss shows how something was sold to us, who gets
          paid, and how. You give the topic; Lumina checks the facts first, then writes it for the
          Boss and the cast.
        </p>
        <div className="sr-acts">
          <button type="button" className="ui-go" onClick={onOne}>
            Make one video
          </button>
          <button type="button" className="ui-chip" onClick={onSeries}>
            Start a series
          </button>
        </div>
      </div>
    </section>
  )
}
