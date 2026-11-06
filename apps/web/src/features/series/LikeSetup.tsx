/**
 * A series made like a sample (`research/ui/app` #like-recipe, #like-cast), in two steps on one
 * page:
 *
 *   The recipe — what the sample is and its beats; the topic of episode 1; who "you" are, picked
 *   as in every Series (`who`), which sets the look of the whole series — or the sample's own
 *   look; how long and how much moves; the voice and the languages; what will never be copied.
 *
 *   The cast — "you" fill the recipe's main role (its first that stays); each other role is the
 *   same in every episode or changes with the topic, described in words, picked from the
 *   Library, or drawn from a picture the creator uploads. Every character is drawn in the
 *   series' look, so a description says who they are, never how they are drawn.
 *
 * Creating it draws the cast's sheets and opens its first episode.
 */
import { useMemo, useState } from 'react'

import type { RoleIn, SampleOut, ShowOut } from '@lumina/client'

import { assetUrl } from '../../api/client'
import { messageOf, shortfallOf } from '../../api/errors'
import { useLanguages, useLibrary, useNewShow, useSample, useSeriesPrices } from '../../api/queries'
import { uploadFile } from '../../api/upload'
import type { Studio } from '../../app/live'
import { IconBack, IconUpload } from '../../ui/icons'
import { languageName, ToldFields, useTold } from './told'
import { STICK, WHO, WhoPick, characterIn, useWhoPicture, whoMissing, type Who } from './who'

type Motion = 'all' | 'some' | 'stills'
type Beat = { name: string; share: number; does: string }
type Role = {
  id: string
  title: string
  line: string
  when: 'every' | 'topic'
  description: string
}
type Recipe = {
  summary: string
  format: string
  language: string
  length_s: number
  shots: number
  seconds_per_shot: number
  beats: Beat[]
  roles: Role[]
  ideas: string[]
  avoid: string[]
}
type Pick = {
  how: 'describe' | 'library' | 'upload'
  description: string
  item: string | null
  asset: string | null
  preview: string | null
  when: 'every' | 'topic'
}

export function LikeSetup({
  s,
  sample,
  onBack,
  onCreated,
}: {
  s: Studio
  sample: string
  onBack: () => void
  /** Created: its first episode is made next, the topic chosen here filled in. */
  onCreated: (show: ShowOut, topic: string) => void
}) {
  const read = useSample(sample)
  if (!read.data || read.data.state !== 'ready')
    return (
      <div className="sr">
        <div className="sr-wait">
          {read.isError
            ? messageOf(read.error)
            : read.data?.state === 'failed'
              ? read.data.problem
              : 'Opening…'}
        </div>
      </div>
    )
  return <Form key={sample} s={s} x={read.data} onBack={onBack} onCreated={onCreated} />
}

function Form({
  s,
  x,
  onBack,
  onCreated,
}: {
  s: Studio
  x: SampleOut
  onBack: () => void
  onCreated: (show: ShowOut, topic: string) => void
}) {
  const recipe = x.recipe as unknown as Recipe
  const prices = useSeriesPrices()
  const languages = useLanguages()
  const make = useNewShow()
  const [step, setStep] = useState<'recipe' | 'cast'>('recipe')
  const [topic, setTopic] = useState(recipe.ideas?.[0] ?? '')
  //: Who "you" are; null: drawn in the sample's own look, every role described.
  const [who, setWho] = useState<Who | null>(STICK)
  const youPicture = useWhoPicture(who ?? STICK)
  const lookIn = who
    ? `the ${WHO.find((w) => w.id === who.kind)!.name} style`
    : 'the sample’s own look'
  //: "You" are the recipe's main role: its first that stays the same every episode.
  const main = who ? (recipe.roles ?? []).find((r) => r.when === 'every')?.id : undefined
  const [seconds, setSeconds] = useState(60)
  const [motion, setMotion] = useState<Motion>('all')
  const [also, setAlso] = useState<string[]>([])
  const [name, setName] = useState('')
  const t = useTold({ language: recipe.language || 'en', subtitles: null }, s.language)
  const [picks, setPicks] = useState<Record<string, Pick>>(() =>
    Object.fromEntries(
      (recipe.roles ?? []).map((r) => [
        r.id,
        {
          how: 'describe',
          description: r.description ?? '',
          item: null,
          asset: null,
          preview: null,
          when: r.when,
        },
      ]),
    ),
  )
  const strip = x.strip as { asset_id: string; at: number }[]
  const sampleLook = strip[Math.min(strip.length - 1, Math.floor(strip.length / 3))]
  const shares = (recipe.beats ?? []).map((b) => Math.max(1, b.share || 1))
  const total = shares.reduce((a, b) => a + b, 0) || 1
  const spoken = useMemo(
    () => (languages.data ?? []).filter((l) => l.can_speak && l.code !== t.told.language),
    [languages.data, t.told.language],
  )
  const moving =
    { all: 1, some: 0.35, stills: 0 }[motion] * seconds * (t.told.language === 'en' ? 1 : 1.45)
  const perEpisode = prices.data
    ? prices.data.research +
      prices.data.write +
      prices.data.board +
      Math.ceil(moving) * prices.data.animate_per_s +
      prices.data.finish +
      also.length * prices.data.language
    : null

  const missingYou = who ? whoMissing(who) : null
  const missingCast = (recipe.roles ?? []).find((r) => {
    if (r.id === main) return false
    const p = picks[r.id]!
    if (p.when === 'topic' && p.how === 'describe') return false
    if (p.how === 'describe') return p.description.trim().length < 3
    if (p.how === 'library') return !p.item
    return !p.asset
  })
  const create = () => {
    if (missingCast || missingYou || !name.trim() || !t.told.voice) return
    const roles: RoleIn[] = (recipe.roles ?? []).map((r) => {
      const p = picks[r.id]!
      return {
        id: r.id,
        title: r.title,
        line: r.line,
        when: p.when,
        description: p.description.trim(),
        library_item_id: p.how === 'library' ? p.item : null,
        asset_id: p.how === 'upload' ? p.asset : null,
      }
    })
    make.mutate(
      {
        name: name.trim(),
        format: 'recipe',
        sample_id: x.id,
        look: who ? 'who' : 'sample',
        character: who ? characterIn(who) : undefined,
        roles,
        also,
        motion,
        seconds,
        language: t.told.language,
        voice: t.told.voice ?? '',
        subtitles: null,
      },
      { onSuccess: (show) => onCreated(show, topic.trim()) },
    )
  }
  const short = shortfallOf(make.error)

  return (
    <div className="sr lk">
      <button
        type="button"
        className="sr-back"
        onClick={step === 'cast' ? () => setStep('recipe') : onBack}
      >
        <IconBack />
        {step === 'cast' ? 'The recipe' : 'Your sample'}
      </button>
      <span className="sr-eyebrow">Make one like this · {step === 'recipe' ? '1' : '2'} of 2</span>
      <h1 className="sr-h1">
        {step === 'recipe' ? 'Here’s how your sample is made' : 'Who’s in it?'}
      </h1>
      <p className="sr-lede">
        {step === 'recipe'
          ? `${fmt(recipe.length_s)} · ${recipe.shots} shots, a new one every ${recipe.seconds_per_shot.toFixed(1)} s. Change anything below and Lumina keeps the rest.`
          : `Your sample has ${recipe.roles.length} roles${main ? ', and you are one of them' : ''}. Pick a character for each other role. A role can stay the same in every episode, or change with each topic. Everyone is drawn in ${lookIn}.`}
      </p>

      {step === 'recipe' ? (
        <div className="sr-su-grid">
          <div className="sr-prev">
            <div className="sr-prev-v">
              {x.video_asset_id ? (
                <video
                  src={assetUrl(x.video_asset_id)}
                  muted
                  loop
                  playsInline
                  autoPlay
                  aria-hidden="true"
                />
              ) : null}
            </div>
            <small>Your sample · plays without sound</small>
            <div className="lk-strip">
              {strip.map((f) => (
                <span key={f.asset_id} style={{ backgroundImage: `url(${assetUrl(f.asset_id)})` }}>
                  <b>{fmt(f.at)}</b>
                </span>
              ))}
            </div>
          </div>
          <div className="sr-steps">
            <section className="sr-step">
              <h3>
                <span className="sr-n">1</span>What it is
              </h3>
              <p className="lk-what">{recipe.summary}</p>
              <div className="lk-share">
                {shares.map((v, k) => (
                  <i key={k} style={{ flex: v / total }} />
                ))}
              </div>
              <ol className="lk-beats">
                {(recipe.beats ?? []).map((b, k) => (
                  <li key={k}>
                    <b>
                      <em>{k + 1}</em>
                      {b.name}
                    </b>
                    <small>
                      {b.does} · {Math.round((shares[k]! / total) * 100)}%
                    </small>
                  </li>
                ))}
              </ol>
            </section>
            <section className="sr-step">
              <h3>
                <span className="sr-n">2</span>Episode 1<small>Lumina checks the facts first</small>
              </h3>
              <label className="sr-field">
                <input
                  value={topic}
                  maxLength={200}
                  aria-label="Topic"
                  onChange={(e) => setTopic(e.target.value)}
                />
              </label>
              <div className="chips lk-topics">
                {(recipe.ideas ?? []).map((idea) => (
                  <button
                    key={idea}
                    type="button"
                    className="ui-chip"
                    aria-pressed={topic === idea}
                    onClick={() => setTopic(idea)}
                  >
                    {idea}
                  </button>
                ))}
              </div>
            </section>
            <section className="sr-step">
              <h3>
                <span className="sr-n">3</span>Who is “you”?
                <small>It sets the look of every episode</small>
              </h3>
              <WhoPick
                value={who ?? STICK}
                off={!who}
                onChange={setWho}
                lead={
                  <button
                    type="button"
                    role="radio"
                    aria-checked={!who}
                    onClick={() => setWho(null)}
                  >
                    <span className="sr-who-pic" aria-hidden="true">
                      {sampleLook ? <img src={assetUrl(sampleLook.asset_id)} alt="" /> : <i>+</i>}
                    </span>
                    <span>
                      <b>Like your sample</b>
                      <small>Its own look; you describe everyone</small>
                    </span>
                  </button>
                }
              />
            </section>
            <section className="sr-step">
              <h3>
                <span className="sr-n">4</span>Length and motion
              </h3>
              <div className="lk-row2">
                <span>Length</span>
                <div className="chips">
                  {[60, 120].map((n) => (
                    <button
                      key={n}
                      type="button"
                      className="ui-chip"
                      aria-pressed={seconds === n}
                      onClick={() => setSeconds(n)}
                    >
                      About {n / 60} minute{n > 60 ? 's' : ''}
                    </button>
                  ))}
                </div>
                <span>Motion</span>
                <div className="chips">
                  {(
                    [
                      ['all', 'Every shot moves'],
                      ['some', 'Animated + still pictures'],
                      ['stills', 'Pictures only'],
                    ] as [Motion, string][]
                  ).map(([k, n]) => (
                    <button
                      key={k}
                      type="button"
                      className="ui-chip"
                      aria-pressed={motion === k}
                      onClick={() => setMotion(k)}
                    >
                      {n}
                    </button>
                  ))}
                </div>
              </div>
              <p className="tk-note">
                {motion === 'all'
                  ? 'Each picture moves for as long as its line.'
                  : motion === 'some'
                    ? 'The writer marks the shots where something happens, about a third: those move, the rest are pictures with a slow camera move.'
                    : 'Pictures with a slow camera move, no clips.'}
                {perEpisode ? ` About ${perEpisode} credits an episode.` : ''}
              </p>
            </section>
            <section className="sr-step">
              <h3>
                <span className="sr-n">5</span>Voice and languages
              </h3>
              <ToldFields t={t} />
              <div className="tk-f lk-also">
                <span className="tk-l">Also make every episode in</span>
                <div className="chips">
                  {spoken.slice(0, 12).map((l) => (
                    <button
                      key={l.code}
                      type="button"
                      className="ui-chip"
                      aria-pressed={also.includes(l.code)}
                      onClick={() =>
                        setAlso((a) =>
                          a.includes(l.code) ? a.filter((y) => y !== l.code) : [...a, l.code],
                        )
                      }
                    >
                      <span lang={l.code}>{l.name}</span>
                    </button>
                  ))}
                </div>
                <p className="tk-note">
                  Same pictures and clips: only the words, the voice and the subtitles are made
                  again
                  {prices.data ? `, ${prices.data.language} credits a language` : ''}.
                </p>
              </div>
            </section>
            <section className="sr-step lk-not">
              <h3>
                <span className="sr-n">6</span>What Lumina won’t copy
              </h3>
              <ul>
                {(recipe.avoid ?? []).map((a) => (
                  <li key={a}>{a}</li>
                ))}
              </ul>
            </section>
            <div className="sr-foot">
              <p>
                {topic.trim().length < 3
                  ? 'Pick or type a topic for episode 1'
                  : 'Next: who’s in it.'}
              </p>
              <button type="button" className="ui-chip" onClick={onBack}>
                Cancel
              </button>
              <button
                type="button"
                className="ui-go"
                disabled={topic.trim().length < 3}
                onClick={() => setStep('cast')}
              >
                Choose the cast
              </button>
            </div>
          </div>
        </div>
      ) : (
        <div className="lk-cast">
          <div className="lk-roles">
            {main && who ? (
              <article className="lk-role">
                <div className="lk-sheet">
                  {youPicture ? (
                    <img src={youPicture} alt="" />
                  ) : (
                    <span>Drawn in {lookIn} once you create the series</span>
                  )}
                </div>
                <div className="lk-rbody">
                  <span className="lk-l">
                    {recipe.roles.find((r) => r.id === main)?.title} · You
                  </span>
                  <p>
                    {WHO.find((w) => w.id === who.kind)!.name}
                    {who.kind === 'custom' && who.description ? `: ${who.description}` : ''}. In
                    every episode. Change “you” on the recipe step.
                  </p>
                </div>
              </article>
            ) : null}
            {(recipe.roles ?? [])
              .filter((r) => r.id !== main)
              .map((r) => (
                <RoleCard
                  key={r.id}
                  role={r}
                  lookIn={lookIn}
                  pick={picks[r.id]!}
                  onPick={(p) => setPicks((all) => ({ ...all, [r.id]: p }))}
                />
              ))}
          </div>
          <aside className="sr-side lk-sum">
            <span className="lk-l">Your series</span>
            <label className="sr-field">
              <input
                value={name}
                maxLength={80}
                placeholder="Name it"
                aria-label="Series name"
                onChange={(e) => setName(e.target.value)}
              />
            </label>
            <div className="sr-checks">
              <div className="ok">
                Recipe<small>From {x.name || 'your sample'}</small>
              </div>
              <div className="ok">
                Episode 1<small>{topic}</small>
              </div>
              <div className={missingYou ? 'now' : 'ok'}>
                You
                <small>
                  {missingYou ??
                    (who ? WHO.find((w) => w.id === who.kind)!.name : 'Like your sample')}
                </small>
              </div>
              <div className={missingCast ? 'now' : 'ok'}>
                Cast
                <small>
                  {missingCast
                    ? `Say who ${missingCast.title.toLowerCase()} is`
                    : `${recipe.roles.length} roles`}
                </small>
              </div>
              <div className="ok">
                Voice
                <small>
                  {languageName(t.told.language)}
                  {also.length ? ` + ${also.map(languageName).join(', ')}` : ''}
                </small>
              </div>
            </div>
            {make.error ? (
              <p className="tk-problem" role="alert">
                {short
                  ? `This needs ${short.needed} credits and you have ${short.available}.`
                  : messageOf(make.error)}
              </p>
            ) : null}
            <small className="sr-cost">
              {prices.data ? `Drawing the cast · ${prices.data.cast} credits now` : ''}
              {perEpisode ? ` · about ${perEpisode} an episode` : ''}
            </small>
            <button
              type="button"
              className="ui-go"
              disabled={
                Boolean(missingCast || missingYou) ||
                !name.trim() ||
                !t.told.voice ||
                make.isPending
              }
              onClick={create}
            >
              {make.isPending ? 'Creating…' : 'Create series'}
            </button>
          </aside>
        </div>
      )}
    </div>
  )
}

function RoleCard({
  role,
  lookIn,
  pick,
  onPick,
}: {
  role: Role
  lookIn: string
  pick: Pick
  onPick: (p: Pick) => void
}) {
  const library = useLibrary()
  const [sending, setSending] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const cast = (library.data ?? []).filter((x) => x.kind === 'person' && x.views.some(Boolean))
  const upload = async (file: File | undefined) => {
    if (!file || !file.type.startsWith('image/')) return
    setSending(true)
    setProblem(null)
    try {
      const up = await uploadFile(file)
      onPick({ ...pick, asset: up.asset_id, preview: URL.createObjectURL(file) })
    } catch (e) {
      setProblem(messageOf(e))
    } finally {
      setSending(false)
    }
  }
  const chosen = pick.how === 'library' ? cast.find((c) => c.id === pick.item) : null
  const picture =
    pick.how === 'upload'
      ? pick.preview
      : chosen?.views.find(Boolean)
        ? assetUrl(chosen.views.find(Boolean)!)
        : null
  return (
    <article className="lk-role">
      <div className="lk-sheet">
        {picture ? (
          <img src={picture} alt="" />
        ) : (
          <span>Drawn in {lookIn} once you create the series</span>
        )}
      </div>
      <div className="lk-rbody">
        <span className="lk-l">
          {role.title}
          <em className={`lk-when ${pick.when}`}>
            {pick.when === 'every' ? 'Every episode' : 'Changes with the topic'}
          </em>
        </span>
        <p>{role.line}</p>
        <div className="chips">
          {(
            [
              ['every', 'The same every episode'],
              ['topic', 'New for each topic'],
            ] as const
          ).map(([w, n]) => (
            <button
              key={w}
              type="button"
              className="ui-chip"
              aria-pressed={pick.when === w}
              onClick={() => onPick({ ...pick, when: w })}
            >
              {n}
            </button>
          ))}
        </div>
        <div className="chips lk-tabs">
          {(
            [
              ['describe', 'Describe'],
              ['library', 'Your Library'],
              ['upload', 'Upload'],
            ] as const
          ).map(([k, n]) => (
            <button
              key={k}
              type="button"
              className="ui-chip"
              aria-pressed={pick.how === k}
              onClick={() => onPick({ ...pick, how: k })}
            >
              {n}
            </button>
          ))}
        </div>
        {pick.how === 'describe' ? (
          <label className="lk-desc">
            <textarea
              rows={3}
              value={pick.description}
              maxLength={500}
              aria-label={`Describe ${role.title}`}
              placeholder={
                pick.when === 'topic'
                  ? 'Leave empty: each episode’s writer describes the one its topic needs'
                  : 'Who they are: age, clothes, colours, what they carry'
              }
              onChange={(e) => onPick({ ...pick, description: e.target.value })}
            />
          </label>
        ) : pick.how === 'library' ? (
          cast.length ? (
            <div className="lk-grid">
              {cast.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  aria-pressed={pick.item === c.id}
                  onClick={() => onPick({ ...pick, item: c.id })}
                >
                  {c.views[0] ? <img src={assetUrl(c.views[0])} alt="" /> : null}
                  <small>{c.name}</small>
                </button>
              ))}
            </div>
          ) : (
            <p className="tk-note">No characters yet. Make one in Library → Characters.</p>
          )
        ) : (
          <label className="lk-dropsm">
            <input
              type="file"
              accept="image/*"
              hidden
              onChange={(e) => void upload(e.target.files?.[0])}
            />
            <IconUpload />
            <b>
              {sending
                ? 'Sending it…'
                : pick.asset
                  ? 'Choose another picture'
                  : 'Drop or choose a picture'}
            </b>
            <small>A drawing, a mascot or a photo. Lumina redraws it once in {lookIn}.</small>
            {problem ? <small className="tk-problem">{problem}</small> : null}
          </label>
        )}
        <small className="lk-whennote">
          {pick.when === 'topic'
            ? 'Each episode draws its own for its topic, in the series’ look.'
            : 'Drawn once, and kept the same in every picture of every episode.'}
        </small>
      </div>
    </article>
  )
}

function fmt(s: number): string {
  const n = Math.round(s)
  return `${Math.floor(n / 60)}:${String(n % 60).padStart(2, '0')}`
}
