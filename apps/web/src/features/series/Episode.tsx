/**
 * One episode's workspace, in the task pages' shell (`#make-<format>` in the design): its bar with
 * the steps, then the step it is at —
 *
 *   Topic → Facts (you check) → Script (you check) → Pictures & voice → Watch
 *
 * A step that runs shows the work card while it does; one that waits for the creator shows what
 * to check, editable, and the price of the next step on the button that starts it.
 */
import { useEffect, useMemo, useState, type ReactNode } from 'react'

import type { EpisodeOut, LanguageOut } from '@lumina/client'

import { assetUrl, downloadUrl } from '../../api/client'
import { messageOf, shortfallOf } from '../../api/errors'
import {
  useEditEpisode,
  useEpisode,
  useEpisodeStep,
  useLanguages,
  useLibrary,
  useMakeEpisode,
  useSeriesFormats,
  useSeriesPrices,
  useStartEpisode,
  useVoices,
  WORKING,
} from '../../api/queries'
import type { Studio } from '../../app/live'
import { Select, type ChoiceGroup } from '../../ui/Select'
import { IconBack, IconCheck, IconSeries, IconSpark } from '../../ui/icons'
import { VoicePick } from '../voice/voices'

const STEPS = ['Topic', 'Facts', 'Script', 'Pictures & voice', 'Watch'] as const

/** Which step an episode is at, by its state. */
function stepOf(e: EpisodeOut | null): number {
  if (!e) return 0
  switch (e.state) {
    case 'researching':
    case 'facts':
      return 1
    case 'writing':
    case 'script':
      return 2
    case 'making':
    case 'rendering':
      return 3
    case 'ready':
      return 4
    default:
      return e.facts ? 1 : 0
  }
}

const HOW: [string, string][] = [
  ['Topic', 'An extreme situation. Pick one of the ideas or type your own.'],
  [
    'Facts',
    'Lumina searches the web and writes a fact sheet: the conditions, what happens to the body minute by minute, the twist, and what must never be said. You check it.',
  ],
  [
    'Script',
    'Eight to ten lines from the checked facts, each with its own picture of what it says, the survival clock and the health bar. You approve every line.',
  ],
  [
    'Pictures & voice',
    'A picture for every line in the look you chose, with “you” in it — the same face throughout — then the narration in the voice you pick, music, and subtitles.',
  ],
  ['Watch', 'A vertical video of about a minute, ready to download and post.'],
]

export function Episode({
  s,
  id,
  topic = '',
  onBack,
  onOpen,
}: {
  s: Studio
  id: string | null
  /** The topic typed before the episode was opened, as a start. */
  topic?: string
  onBack: () => void
  onOpen: (id: string) => void
}) {
  const episode = useEpisode(id)
  const e = episode.data ?? null
  const at = stepOf(e)
  const working = e ? WORKING.has(e.state) : false
  const title = e ? e.title || e.topic : 'New episode'

  return (
    <div className="tk sr-ep">
      <div className="tk-bar">
        <button type="button" className="tk-back" aria-label="Back to Series" onClick={onBack}>
          <IconBack />
        </button>
        <span className="tk-ico" aria-hidden="true">
          <IconSeries />
        </span>
        <span className="tk-name">
          <b>{title}</b>
          <small>
            Could You Survive? · {e ? `${whoName(e)} · ${languageName(e.language)}` : 'New episode'}
          </small>
        </span>
        <nav className="tk-steps" aria-label="Steps">
          {STEPS.map((label, i) => {
            const done = i < at || (e?.state === 'ready' && i === at)
            return (
              <span key={label} className="tk-step">
                {i ? <i aria-hidden="true" /> : null}
                <button
                  type="button"
                  className={i === at ? 'now' : done ? 'done' : undefined}
                  aria-current={i === at ? 'step' : undefined}
                  disabled
                >
                  <span>{done ? <IconCheck /> : i + 1}</span>
                  {label}
                </button>
              </span>
            )
          })}
        </nav>
        {e ? (
          <span className="tk-saved" data-busy={working || undefined} role="status">
            <i aria-hidden="true" />
            {working ? 'Working…' : 'Saved'}
          </span>
        ) : null}
      </div>

      <div className="tk-body">
        {!id ? (
          <Topic initial={topic} onStarted={onOpen} />
        ) : !e ? (
          <div className="sr-wait">{episode.isError ? messageOf(episode.error) : 'Opening…'}</div>
        ) : working ? (
          <Working e={e} />
        ) : e.state === 'facts' ? (
          <Facts e={e} />
        ) : e.state === 'script' ? (
          <Script s={s} e={e} />
        ) : e.state === 'ready' ? (
          <Watch s={s} e={e} />
        ) : (
          <Stopped e={e} />
        )}
      </div>
    </div>
  )
}

/** "nih.gov" from a page's address; an older episode's source is already just the site. */
function site(source: string): string {
  try {
    return new URL(source).hostname.replace(/^www\./, '')
  } catch {
    return source
  }
}

/** Who "you" is, in a word, for the bar. */
function whoName(e: EpisodeOut): string {
  const kind = (e.character as { kind?: string })?.kind ?? 'stick'
  return kind === 'stick'
    ? 'Stick'
    : kind === 'historic'
      ? 'Historic figure'
      : kind === 'library'
        ? 'Your character'
        : 'A person'
}

function languageName(code: string): string {
  try {
    return new Intl.DisplayNames(['en'], { type: 'language' }).of(code) ?? code
  } catch {
    return code
  }
}

/** The step's card and, beside it, how the format is made — as on the task pages. */
function Setup({ children }: { children: ReactNode }) {
  return (
    <div className="tk-setup">
      <section className="tk-sheet">{children}</section>
      <aside className="tk-how">
        <span className="tk-l">How Could You Survive? is made</span>
        <ol>
          {HOW.map(([b, p]) => (
            <li key={b}>
              <b>{b}</b>
              <span>{p}</span>
            </li>
          ))}
        </ol>
        <p className="tk-note">
          Close the tab at any step: the work keeps going, and the episode waits in Series.
        </p>
      </aside>
    </div>
  )
}

function Problem({ error, fallback }: { error: unknown; fallback?: string }) {
  if (!error) return null
  const short = shortfallOf(error)
  return (
    <p className="tk-problem" role="alert">
      {short
        ? `This step needs ${short.needed} credits and you have ${short.available}.`
        : messageOf(error, fallback)}
    </p>
  )
}

// ------------------------------------------------------------------ topic

type Kind = 'stick' | 'person' | 'historic' | 'library'
type LookId = 'sketch' | 'painted' | 'photo'

const WHO: { id: Kind; name: string; line: string; look: LookId }[] = [
  {
    id: 'stick',
    name: 'Stick',
    line: 'The show’s stickman, drawn the same in every shot',
    look: 'sketch',
  },
  {
    id: 'person',
    name: 'A person',
    line: 'Anyone you describe, the same face in every picture',
    look: 'photo',
  },
  {
    id: 'historic',
    name: 'A historic figure',
    line: 'Someone from another time, as they were',
    look: 'painted',
  },
  {
    id: 'library',
    name: 'From your Library',
    line: 'A character you have already made',
    look: 'painted',
  },
]
const LOOKS: [LookId, string][] = [
  ['sketch', 'Sketchbook'],
  ['painted', 'Painted'],
  ['photo', 'Photo-real'],
]
const EXAMPLE: Partial<Record<Kind, string>> = {
  person: 'A woman in her thirties in hiking clothes and a red jacket',
  historic: 'A Roman legionary in AD 79, in armour and a red tunic',
}

function Topic({ initial, onStarted }: { initial: string; onStarted: (id: string) => void }) {
  const formats = useSeriesFormats()
  const prices = useSeriesPrices()
  const library = useLibrary()
  const start = useStartEpisode()
  const [topic, setTopic] = useState(initial)
  const [kind, setKind] = useState<Kind>('stick')
  const [who, setWho] = useState('')
  const [item, setItem] = useState<string | null>(null)
  const [look, setLook] = useState<LookId>('sketch')
  const ideas = formats.data?.find((f) => f.id === 'survive')?.ideas ?? []
  //: Characters of the Library that are drawn and can be "you".
  const cast = (library.data ?? []).filter((x) => x.kind === 'person' && x.views.some(Boolean))
  const missing =
    topic.trim().length < 3
      ? 'Pick or type a situation'
      : (kind === 'person' || kind === 'historic') && who.trim().length < 3
        ? 'Say who they are'
        : kind === 'library' && !item
          ? 'Pick a character'
          : null
  const go = () => {
    if (missing) return
    start.mutate(
      {
        topic: topic.trim(),
        look,
        character: {
          kind,
          description: kind === 'person' || kind === 'historic' ? who.trim() : '',
          library_item_id: kind === 'library' ? item : null,
        },
      },
      { onSuccess: (made) => onStarted(made.id) },
    )
  }
  return (
    <Setup>
      <header>
        <h2>What&rsquo;s this episode about?</h2>
        <p>An extreme situation, and the question: could you survive it?</p>
      </header>
      <label className="tk-f">
        <span className="tk-l">This episode</span>
        <input
          className="sr-input"
          value={topic}
          maxLength={200}
          autoFocus
          placeholder="24 hours at the South Pole, in jeans"
          onChange={(ev) => setTopic(ev.target.value)}
          onKeyDown={(ev) => ev.key === 'Enter' && go()}
        />
      </label>
      <div className="tk-f">
        <span className="tk-l">Ideas</span>
        <div className="sr-ideas">
          {ideas.map((idea) => (
            <button
              key={idea}
              type="button"
              aria-pressed={topic === idea}
              onClick={() => setTopic(idea)}
            >
              {idea}
            </button>
          ))}
        </div>
      </div>

      <div className="tk-f">
        <span className="tk-l">Who is &ldquo;you&rdquo;?</span>
        <div className="sr-who" role="radiogroup" aria-label="Who is you">
          {WHO.map((w) => (
            <button
              key={w.id}
              type="button"
              role="radio"
              aria-checked={kind === w.id}
              onClick={() => {
                setKind(w.id)
                setLook(w.look)
              }}
            >
              <b>{w.name}</b>
              <small>{w.line}</small>
            </button>
          ))}
        </div>
      </div>
      {kind === 'person' || kind === 'historic' ? (
        <label className="tk-f">
          <span className="tk-l">Who they are</span>
          <input
            className="sr-input"
            value={who}
            maxLength={300}
            placeholder={EXAMPLE[kind]}
            onChange={(ev) => setWho(ev.target.value)}
          />
        </label>
      ) : null}
      {kind === 'library' ? (
        <div className="tk-f">
          <span className="tk-l">Your characters</span>
          {cast.length ? (
            <div className="sr-cast">
              {cast.map((x) => (
                <button
                  key={x.id}
                  type="button"
                  aria-pressed={item === x.id}
                  onClick={() => setItem(x.id)}
                >
                  <span>{x.views[0] ? <img src={assetUrl(x.views[0])} alt="" /> : null}</span>
                  <small>{x.name}</small>
                </button>
              ))}
            </div>
          ) : (
            <p className="tk-note">
              No characters yet. Make one in Library → Characters, then come back.
            </p>
          )}
        </div>
      ) : null}
      <div className="tk-f">
        <span className="tk-l">Look</span>
        <div className="sr-looks" role="radiogroup" aria-label="Look">
          {LOOKS.map(([id, name]) => (
            <button
              key={id}
              type="button"
              role="radio"
              aria-checked={look === id}
              onClick={() => setLook(id)}
            >
              {name}
            </button>
          ))}
        </div>
      </div>

      <Problem error={start.error} />
      <footer>
        <span className="tk-cost">
          {missing ??
            (prices.data
              ? `Looking up the facts · ${prices.data.research} credits · the video later · ${
                  kind === 'stick' ? prices.data.make : prices.data.make_cast
                }`
              : '')}
        </span>
        <button
          type="button"
          className="ui-go"
          disabled={Boolean(missing) || start.isPending}
          onClick={go}
        >
          {start.isPending ? 'Starting…' : 'Check the facts'}
        </button>
      </footer>
    </Setup>
  )
}

// ---------------------------------------------------------------- working

const WORK: Record<string, { h: string; rows: [string, string][] }> = {
  researching: {
    h: 'Looking up the facts',
    rows: [
      ['Searching the web', 'Medical and science sources, agencies, encyclopedias'],
      ['Writing the fact sheet', 'Only what reliable sources agree on'],
    ],
  },
  writing: {
    h: 'Writing the script',
    rows: [
      ['Beats', 'The hook, the threats in time order, the twist, the verdict'],
      ['Shots', 'Stick’s pose, the clock and the health bar for every beat'],
    ],
  },
  making: {
    h: 'Drawing, voicing and scoring',
    rows: [
      ['Pictures', 'Sketchbook backgrounds and props'],
      ['Voice', 'Every line, in the voice you picked'],
      ['Music and subtitles', 'A score for the place, and the line underneath'],
    ],
  },
  rendering: {
    h: 'Putting the video together',
    rows: [['Every frame', 'Stick, the clock, the captions, the sound']],
  },
}

function Working({ e }: { e: EpisodeOut }) {
  const w = WORK[e.state] ?? WORK.researching!
  const share = { researching: 0.2, writing: 0.45, making: 0.7, rendering: 0.9 }[e.state] ?? 0.1
  return (
    <div className="tk-work">
      <section className="tk-job" aria-live="polite">
        <span className="tk-ring" data-state="busy" aria-hidden="true">
          <IconSpark />
        </span>
        <h2>{w.h}</h2>
        <div className="tk-prog" role="progressbar" aria-label="Progress">
          <i style={{ transform: `scaleX(${share})` }} />
        </div>
        <small className="tk-pt">Charged only once it has worked</small>
        <ol className="tk-feed tk-rows">
          {w.rows.map(([b, n], i) => (
            <li key={b} data-at={i === 0 ? 'now' : 'waiting'}>
              <span className="tk-mark" aria-hidden="true" />
              <span>
                <b>{b}</b>
                <small>{n}</small>
              </span>
              <time />
            </li>
          ))}
        </ol>
        <p className="tk-note">You can close this tab. It carries on, and waits in Series.</p>
      </section>
    </div>
  )
}

// ------------------------------------------------------------------ facts

function Facts({ e }: { e: EpisodeOut }) {
  const prices = useSeriesPrices()
  const edit = useEditEpisode(e.id)
  const step = useEpisodeStep(e.id)
  const [sheet, setSheet] = useState(e.facts)
  useEffect(() => setSheet(e.facts), [e.facts])
  const changed = sheet.trim() !== e.facts.trim()
  const write = () => {
    if (changed) edit.mutate({ facts: sheet }, { onSuccess: () => step.mutate('write') })
    else step.mutate('write')
  }
  return (
    <Setup>
      <header>
        <h2>Check the facts</h2>
        <p>
          Only these numbers and claims go into the script. Correct anything that is wrong, or take
          out what you would rather not say, then write the script.
        </p>
      </header>
      {e.problem ? <p className="tk-problem">{e.problem}</p> : null}
      <label className="tk-f">
        <span className="tk-l">
          Fact sheet <small>{e.sources.length ? `from ${e.sources.length} sources` : ''}</small>
        </span>
        <textarea
          className="tk-script sr-facts"
          value={sheet}
          rows={14}
          onChange={(ev) => setSheet(ev.target.value)}
        />
      </label>
      {e.sources.length ? (
        <div className="sr-sources" aria-label="Sources">
          {e.sources.map((x) => (
            <a key={x} href={x} target="_blank" rel="noreferrer" title={x}>
              {site(x)}
            </a>
          ))}
        </div>
      ) : null}
      <Problem error={edit.error ?? step.error} />
      <footer>
        <span className="tk-cost">
          {prices.data ? `Writing the script · ${prices.data.write} credits` : ''}
        </span>
        <span className="sr-acts">
          <button
            type="button"
            className="ui-chip"
            disabled={step.isPending}
            onClick={() => step.mutate('research')}
          >
            Look up again
          </button>
          <button
            type="button"
            className="ui-go"
            disabled={!sheet.trim() || step.isPending || edit.isPending}
            onClick={write}
          >
            {step.isPending ? 'Starting…' : 'Write the script'}
          </button>
        </span>
      </footer>
    </Setup>
  )
}

// ----------------------------------------------------------------- script

/** The make step's price: a cast is drawn from a portrait, and costs more. */
function makePrice(e: EpisodeOut, prices: { make: number; make_cast: number }): number {
  return (e.character as { kind?: string })?.kind &&
    (e.character as { kind?: string }).kind !== 'stick'
    ? prices.make_cast
    : prices.make
}

type Shot = {
  clock?: string
  card?: { kicker: string; big: string; small?: string }
  stat?: { big: string; small: string }
  verdict?: string
  stick?: string
}

/** What is on screen at a beat, in a few words. */
function onScreen(shot: Shot | undefined): string {
  if (!shot) return ''
  const words = shot.card?.big ?? (shot.stat ? `${shot.stat.big} · ${shot.stat.small}` : '')
  return [
    shot.verdict ? `Verdict: ${shot.verdict}` : words,
    shot.stick ? `Stick: ${shot.stick}` : '',
  ]
    .filter(Boolean)
    .join(' · ')
}

type Film = {
  shots?: (Shot & { bg?: string })[]
  pictures?: { name: string; kind: string; prompt: string; you?: boolean }[]
}

/** The picture a line is shown over — and none when it shares the line before's. */
function pictureOf(film: Film, i: number) {
  const bg = film.shots?.[i]?.bg
  if (!bg || (i > 0 && film.shots?.[i - 1]?.bg === bg)) return null
  return film.pictures?.find((p) => p.name === bg) ?? null
}

function spoken(languages: LanguageOut[]): ChoiceGroup[] {
  const can = languages.filter((l) => l.can_speak)
  return [
    { choices: can.map((l) => ({ value: l.code, label: l.name, hint: l.english, lang: l.code })) },
  ]
}

function Script({ s, e }: { s: Studio; e: EpisodeOut }) {
  const prices = useSeriesPrices()
  const edit = useEditEpisode(e.id)
  const step = useEpisodeStep(e.id)
  const make = useMakeEpisode(e.id)
  const film = e.film as {
    beats?: string[]
    shots?: Shot[]
    pictures?: { name: string; kind: string; prompt: string }[]
  }
  const [beats, setBeats] = useState<string[]>(film.beats ?? [])
  useEffect(() => setBeats((e.film as { beats?: string[] }).beats ?? []), [e.film])
  const changed = JSON.stringify(beats) !== JSON.stringify(film.beats ?? [])

  return (
    <Setup>
      <header>
        <h2>Check the script</h2>
        <p>
          Every line is said as written. Change any of them; what is on screen follows the shot.
        </p>
      </header>
      {e.problem ? <p className="tk-problem">{e.problem}</p> : null}
      <ol className="sr-beats">
        {beats.map((b, i) => (
          <li key={i}>
            <time>{film.shots?.[i]?.clock ?? ''}</time>
            <span>
              <textarea
                value={b}
                rows={2}
                aria-label={`Line ${i + 1}`}
                onChange={(ev) => setBeats(beats.map((x, k) => (k === i ? ev.target.value : x)))}
              />
              <small>{onScreen(film.shots?.[i])}</small>
              {pictureOf(film, i) ? (
                <small className="sr-pic-line">
                  <b>{pictureOf(film, i)!.you ? 'Picture, with you' : 'Picture'}</b>{' '}
                  {pictureOf(film, i)!.prompt}
                </small>
              ) : null}
            </span>
          </li>
        ))}
      </ol>
      <Told
        s={s}
        e={e}
        cost={
          prices.data ? `Pictures, voice, music and the video · ${prices.data.make} credits` : ''
        }
        busy={make.isPending || edit.isPending}
        error={make.error ?? edit.error ?? step.error}
        extra={
          <button
            type="button"
            className="ui-chip"
            disabled={step.isPending}
            onClick={() => step.mutate('write')}
          >
            Write again
          </button>
        }
        onMake={(body) => {
          if (changed)
            edit.mutate(
              { beats: beats.map((b) => b.trim()) },
              { onSuccess: () => make.mutate(body) },
            )
          else make.mutate(body)
        }}
        canMake={beats.every((b) => b.trim())}
      />
    </Setup>
  )
}

/** How the episode is told — its language, voice and subtitles — and the button that makes it. */
function Told({
  s,
  e,
  cost,
  busy,
  error,
  extra,
  canMake,
  onMake,
}: {
  s: Studio
  e: EpisodeOut
  cost: string
  busy: boolean
  error: unknown
  extra?: ReactNode
  canMake: boolean
  onMake: (body: { language: string; voice: string; subtitles: string | null }) => void
}) {
  const languages = useLanguages()
  const [language, setLanguage] = useState(e.language || 'en')
  const [subtitles, setSubtitles] = useState<string>(
    e.subtitles ?? (s.language && s.language !== 'en' ? s.language : 'none'),
  )
  const voices = useVoices(language)
  const all = useMemo(() => (voices.data ?? []).filter((v) => !v.unavailable), [voices.data])
  const [voice, setVoice] = useState<string | null>(e.voice || null)
  useEffect(() => {
    if (!all.length) return
    if (!voice || !all.some((v) => v.id === voice))
      setVoice((all.find((v) => v.mine) ?? all[0]!).id)
  }, [all, voice])
  const under: ChoiceGroup[] = [
    { choices: [{ value: 'none', label: 'No subtitles' }] },
    {
      label: 'Under it',
      choices: (languages.data ?? [])
        .filter((l) => l.can_render && l.code !== language)
        .map((l) => ({ value: l.code, label: l.name, hint: l.english, lang: l.code })),
    },
  ]
  return (
    <>
      <div className="sr-told">
        <div className="tk-f">
          <span className="tk-l">Spoken in</span>
          <Select
            className="tk-selbtn"
            label="Spoken in"
            value={language}
            groups={spoken(languages.data ?? [])}
            onChange={setLanguage}
          />
        </div>
        <div className="tk-f">
          <span className="tk-l">Voice</span>
          <VoicePick voices={all} value={voice} language={language} onPick={setVoice} />
        </div>
        <div className="tk-f">
          <span className="tk-l">Subtitles</span>
          <Select
            className="tk-selbtn"
            label="Subtitles"
            value={subtitles}
            groups={under}
            onChange={setSubtitles}
          />
        </div>
      </div>
      <Problem error={error} />
      <footer>
        <span className="tk-cost">{cost}</span>
        <span className="sr-acts">
          {extra}
          <button
            type="button"
            className="ui-go"
            disabled={!voice || busy || !canMake}
            onClick={() =>
              voice &&
              onMake({ language, voice, subtitles: subtitles === 'none' ? null : subtitles })
            }
          >
            {busy ? 'Starting…' : 'Make the video'}
          </button>
        </span>
      </footer>
    </>
  )
}

// ------------------------------------------------------------------ watch

function Watch({ s, e }: { s: Studio; e: EpisodeOut }) {
  const [again, setAgain] = useState(false)
  const make = useMakeEpisode(e.id)
  const prices = useSeriesPrices()
  if (!e.video_asset_id) return <Stopped e={e} />
  const file = (e.title || 'episode').replace(/[^\w\- ]+/g, '').slice(0, 60) || 'episode'
  return (
    <div className="sr-watchpage">
      <video className="sr-player" src={assetUrl(e.video_asset_id)} controls playsInline />
      <section className="tk-sheet sr-done">
        <header>
          <h2>{e.title}</h2>
          <p>
            Could You Survive? · {languageName(e.language)}
            {e.subtitles ? ` with ${languageName(e.subtitles)} subtitles` : ''}
          </p>
        </header>
        <div className="sr-acts">
          <a className="ui-go" href={downloadUrl(e.video_asset_id, file)}>
            Download
          </a>
          <button type="button" className="ui-chip" onClick={() => setAgain((a) => !a)}>
            {again ? 'Keep this one' : 'Another voice or language'}
          </button>
        </div>
        {again ? (
          <Told
            s={s}
            e={e}
            cost={
              prices.data
                ? `The voice and the video again · ${makePrice(e, prices.data)} credits`
                : ''
            }
            busy={make.isPending}
            error={make.error}
            canMake
            onMake={(body) => make.mutate(body)}
          />
        ) : null}
        {e.sources.length ? (
          <p className="tk-note">Facts from {[...new Set(e.sources.map(site))].join(', ')}.</p>
        ) : null}
      </section>
    </div>
  )
}

// ---------------------------------------------------------------- stopped

function Stopped({ e }: { e: EpisodeOut }) {
  const step = useEpisodeStep(e.id)
  return (
    <div className="tk-work">
      <section className="tk-job" aria-live="polite">
        <span className="tk-ring" data-state="bad" aria-hidden="true">
          <IconSpark />
        </span>
        <h2>This stopped before it was ready</h2>
        <small className="tk-pt">
          {e.problem ?? 'One of the steps did not finish.'} Nothing was charged for it.
        </small>
        <Problem error={step.error} />
        <div className="tk-again">
          <button
            type="button"
            className="ui-go"
            disabled={step.isPending}
            onClick={() => step.mutate('research')}
          >
            {step.isPending ? 'Trying again…' : 'Try again'}
          </button>
        </div>
      </section>
    </div>
  )
}
