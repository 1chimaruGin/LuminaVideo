/**
 * Create → Explainer (`research/ui/explain3`, approved 9 Nov 2026): one Explainer, told any way,
 * in any look — from a question, the creator's own script, or their notes or a link.
 *
 * Easy first, like Story: one box (where it comes from, what to explain, how it is told), ideas
 * that suit the way picked, the look, then "Find the facts". Everything else is set and folded
 * under "More options", remembered open for whoever opens it: who is on screen (a narrator alone,
 * a stick-figure "you", or one of the creator's Library characters), the voice, the language and
 * subtitles, plain words or a little more detail, stills or a mix, the length, titles and numbers
 * on screen, and a series — beside the plan of what each step costs.
 */
import { useEffect, useState, type CSSProperties } from 'react'

import { assetUrl } from '../../api/client'
import { messageOf, shortfallOf } from '../../api/errors'
import {
  useAngles,
  useCredits,
  useLanguages,
  useLibrary,
  useNewShow,
  useSeriesPrices,
  useStartEpisode,
} from '../../api/queries'
import { Select, type ChoiceGroup } from '../../ui/Select'
import { IconBack } from '../../ui/icons'
import { VoicePick, bareName } from '../voice/voices'
import type { Place } from './Series'
import { ANGLES_SOON } from './angles'
import { Pick } from './StoryNew'
import { languageName, spoken, useTold } from './told'
import { nameOfLook } from './who'
import { exampleOf } from '../home/examples'

type Source = 'question' | 'script' | 'notes'
const SOURCES: [Source, string][] = [
  ['question', 'Ask a question'],
  ['script', 'My script'],
  ['notes', 'Notes or a link'],
]

/** Any look goes with any way of telling (`formats.EXPLAINER_LOOKS`). */
const LOOKS: { id: string; name: string; pic: string }[] = [
  { id: 'collage', name: 'Collage', pic: '/series/origins.webp' },
  { id: 'stick', name: 'Stick figure', pic: '/series/who/stick.webp' },
  { id: 'painted', name: 'Painted history', pic: '/series/oneday.webp' },
  { id: 'cozy', name: 'Cozy cartoon', pic: '/series/who/cozy.webp' },
  { id: 'anime', name: 'Anime', pic: '/generate/anime_market.jpg' },
  { id: 'clay', name: '3D clay', pic: '/series/looks/clay.jpg' },
  { id: 'water', name: 'Watercolour', pic: '/series/looks/water.jpg' },
  //: Made with Lumina's The Dog Shogun and The Stone Club, made again (9 Nov 2026).
  { id: 'history', name: nameOfLook('history')!, pic: '/series/who/historic.webp' },
  { id: 'cave', name: nameOfLook('cave')!, pic: '/series/who/caveman.webp' },
]
/** The look a way of telling starts in, until the creator picks one (`formats.ANGLE_LOOK`). */
const ANGLE_LOOK: Record<string, string> = {
  survive: 'stick',
  origins: 'collage',
  one_day: 'painted',
}

type Host = 'none' | 'stick' | 'library'

/** The Long Con's format id: its own steps (`ConSteps`), started from here. */
const LONG_CON = 'long_con'

/** When only some shots move, about this share of the length does (`like.SOME_AT_MOST`). */
const MIX_SHARE = 0.45
const MORE_KEY = 'lumina.explainer.more'

function remembered(): boolean {
  try {
    return localStorage.getItem(MORE_KEY) === '1'
  } catch {
    return false
  }
}

const IconPerson = () => (
  <svg
    width="18"
    height="18"
    viewBox="0 0 18 18"
    aria-hidden="true"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.5"
  >
    <circle cx="9" cy="6.5" r="3" />
    <path d="M3.5 15.5c.8-2.8 3-4.3 5.5-4.3s4.7 1.5 5.5 4.3" />
  </svg>
)

export function ExplainerNew({
  onBack,
  onOpen,
  go: goTo,
  ready,
  angle: startAngle,
  topic: startTopic,
  example: exampleId,
}: {
  onBack: () => void
  onOpen: (id: string) => void
  go: (p: Place) => void
  /** A ready-made series opened from Create: The Long Con (an Explainer since 9 Nov 2026). */
  ready?: string
  /** The way of telling picked on Create, if one was. */
  angle?: string
  topic?: string
  /** A Made with Lumina example to make one like ("Change…" in its quick box on Home): its
   *  way of telling, look and who is on screen, under a "Like Noodles" chip. */
  example?: string
}) {
  const angles = useAngles()
  const prices = useSeriesPrices()
  const credits = useCredits()
  const languages = useLanguages()
  const library = useLibrary()
  const begin = useStartEpisode()
  const newShow = useNewShow()
  const t = useTold({})
  //: Library characters that are drawn, to put on screen.
  const drawn = (library.data ?? []).filter((x) => x.kind === 'person' && x.views.some(Boolean))

  const [source, setSource] = useState<Source>('question')
  const [text, setText] = useState(startTopic ?? '')
  const [title, setTitle] = useState('')
  const [link, setLink] = useState('')
  const found = exampleOf(exampleId)
  const like = found?.make?.format === 'explainer' ? { ...found, make: found.make } : null
  const [from, setFrom] = useState(like)
  const [angle, setAngle] = useState(
    like ? like.make.angle : ANGLES_SOON.some(([id]) => id === startAngle) ? startAngle! : 'picks',
  )
  const [picked, setPicked] = useState<string | null>(like?.make.look ?? null)
  const look = picked ?? ANGLE_LOOK[angle] ?? 'collage'
  const [host, setHost] = useState<Host>(like?.make.host ? 'stick' : 'none')
  //: "Start blank": the example's settings go, and the page is as it is from Create.
  const blank = () => {
    setFrom(null)
    setAngle('picks')
    setPicked(null)
    setHost('none')
  }
  const [hostItem, setHostItem] = useState<string | null>(null)
  const [detail, setDetail] = useState(false)
  const [titles, setTitles] = useState(true)
  const [motion, setMotion] = useState<'stills' | 'some'>('stills')
  const [seconds, setSeconds] = useState(60)
  const [series, setSeries] = useState(false)
  const [seriesName, setSeriesName] = useState('')
  const [more, setMore] = useState(remembered)
  const [longCon, setLongCon] = useState(ready === LONG_CON)
  useEffect(() => {
    try {
      localStorage.setItem(MORE_KEY, more ? '1' : '0')
    } catch {
      // Not remembered: it opens closed next time.
    }
  }, [more])

  const list: [string, string][] = angles.data?.map((a) => [a.id, a.name]) ?? ANGLES_SOON
  const chosen = angles.data?.find((a) => a.id === angle)
  const ideas = chosen?.ideas ?? []
  const words = text.trim().split(/\s+/).filter(Boolean).length
  const material = source === 'notes' ? [link.trim(), text.trim()].filter(Boolean).join('\n\n') : ''
  //: What it is about: the question; a script's or notes' title, or their first words.
  const topic =
    source === 'question'
      ? text.trim()
      : title.trim() ||
        (source === 'notes' && !text.trim() ? link.trim() : text.trim())
          .split(/\s+/)
          .slice(0, 8)
          .join(' ')
          .slice(0, 120)
  const missing =
    source === 'question' && text.trim().length < 3
      ? 'Ask your question'
      : source === 'script' && words < 5
        ? 'Paste your script'
        : source === 'notes' && !link.trim() && words < 5
          ? 'Paste a link or your notes'
          : host === 'library' && !hostItem
            ? 'Pick who is on screen'
            : !t.told.voice
              ? 'Pick a voice'
              : series && !seriesName.trim()
                ? 'Name your series'
                : null

  const character =
    host === 'library' && hostItem
      ? { kind: 'library' as const, library_item_id: hostItem }
      : { kind: 'stick' as const }
  const shared = {
    angle,
    host: host !== 'none',
    character,
    titles,
    detail,
    motion,
    seconds,
    language: t.told.language,
    voice: t.told.voice ?? '',
    subtitles: t.told.subtitles,
  }
  const start = (showId: string | null) =>
    begin.mutate(
      {
        format: 'explainer',
        topic,
        script: source === 'script' ? text : '',
        material,
        look,
        show_id: showId,
        ...shared,
      },
      { onSuccess: (made) => onOpen(made.id) },
    )
  const go = () => {
    if (missing || begin.isPending || newShow.isPending) return
    if (!series) return start(null)
    //: Made a series: the angle, look and who is on screen are the series', every episode.
    newShow.mutate(
      { name: seriesName.trim(), format: 'explainer', story_look: look, ...shared },
      { onSuccess: (show) => start(show.id) },
    )
  }
  const short = shortfallOf(begin.error ?? newShow.error)
  const problem = begin.error || newShow.error

  //: What each step holds; a script of the creator's own needs no facts looked up.
  const p = prices.data
  const own = source === 'script'
  const moving = motion === 'some' ? Math.round(seconds * MIX_SHARE) * (p?.animate_per_s ?? 0) : 0
  const total = p ? (own ? 0 : p.research) + p.write + p.board + moving + p.finish : null
  const first = p ? (own ? p.write : p.research) : null
  const have = credits.data?.available
  const voice = t.voices.find((v) => v.id === t.told.voice)
  const voiceName = voice ? voice.name || bareName(voice.id) : 'a voice'
  const subs = t.told.subtitles ? languageName(t.told.subtitles) : null
  const summary = [
    host === 'none' ? 'Narrator only' : host === 'stick' ? 'A stick-figure you' : 'Your character',
    voiceName.charAt(0).toUpperCase() + voiceName.slice(1),
    `${languageName(t.told.language)}${subs ? `, ${subs} subs` : ''}`,
    motion === 'some' ? 'Mix' : 'Stills',
    `${seconds} s`,
    titles ? 'titles on' : 'no titles',
  ].join(' · ')
  const under: ChoiceGroup[] = [
    { choices: [{ value: 'none', label: 'No subtitles' }] },
    {
      label: 'Under it',
      choices: (languages.data ?? [])
        .filter((l) => l.can_render && l.code !== t.told.language)
        .map((l) => ({ value: l.code, label: l.name, hint: l.english, lang: l.code })),
    },
  ]
  const label = own ? 'Use my script' : 'Find the facts'
  const button = (
    <button
      type="button"
      className="ui-go sx-go"
      disabled={Boolean(missing) || begin.isPending || newShow.isPending}
      title={missing ?? undefined}
      onClick={go}
    >
      {begin.isPending || newShow.isPending ? 'Starting…' : label}
      {first !== null ? <em>{first}</em> : null}
    </button>
  )
  const problemLine = problem ? (
    <p className="tk-problem" role="alert">
      {short
        ? `This needs ${short.needed} credits and you have ${short.available}.`
        : messageOf(problem)}
    </p>
  ) : null

  return (
    <div className="sr sx">
      <button type="button" className="sr-back" onClick={onBack}>
        <IconBack />
        Create
      </button>
      <h1 className="sr-h1">What do you want explained?</h1>
      {from && !longCon ? (
        <div className="sx-from" role="status">
          <img src={`/examples/${from.id}.webp`} alt="" />
          <span>
            <b>
              Like <em>{from.title}</em>
            </b>
            <small>
              {[
                list.find(([id]) => id === from.make.angle)?.[1],
                nameOfLook(from.make.look),
                from.make.host ? 'A stick-figure you' : null,
              ]
                .filter(Boolean)
                .join(' · ')}{' '}
              — change anything below
            </small>
          </span>
          <button type="button" className="ui-chip" onClick={blank}>
            Start blank
          </button>
        </div>
      ) : null}

      {longCon ? (
        <>
          <LongCon
            onOne={() => goTo({ new: 'own', format: LONG_CON })}
            onSeries={() => goTo({ setup: LONG_CON })}
          />
          <button
            type="button"
            className="sr-linkish sx-backlink"
            onClick={() => setLongCon(false)}
          >
            ‹ Back to your own explainer
          </button>
        </>
      ) : (
        <>
          <form
            className="sx-box"
            aria-label="What to explain"
            onSubmit={(e) => e.preventDefault()}
          >
            <Pick
              tabs
              label="What it is about"
              value={source}
              options={SOURCES}
              onPick={setSource}
            />
            {source === 'notes' ? (
              <input
                className="sx-in sx-link"
                value={link}
                maxLength={500}
                inputMode="url"
                placeholder="Paste a link — an article, a Wikipedia page, a news story"
                aria-label="A link"
                onChange={(e) => setLink(e.target.value)}
              />
            ) : null}
            {source !== 'question' ? (
              <input
                className="sx-title"
                value={title}
                maxLength={120}
                placeholder="Its title (optional)"
                aria-label="Title"
                onChange={(e) => setTitle(e.target.value)}
              />
            ) : null}
            <textarea
              className="sx-text"
              data-long={source !== 'question' || undefined}
              value={text}
              maxLength={source === 'question' ? 200 : 6000}
              rows={source === 'question' ? 2 : 6}
              aria-label={
                source === 'script'
                  ? 'Your script'
                  : source === 'notes'
                    ? 'Your notes'
                    : 'Your question'
              }
              placeholder={
                source === 'script'
                  ? 'One line for each picture. Lumina keeps your words and plans the pictures.'
                  : source === 'notes'
                    ? '…or paste your notes. Lumina explains what is here in plain words, and checks it against other sources.'
                    : (ideas[0] ?? 'Why do jeans have a tiny pocket?')
              }
              onChange={(e) => {
                setText(e.target.value)
                //: Grows with what is written, up to a point: no grip to drag.
                e.target.style.height = 'auto'
                e.target.style.height = `${Math.min(e.target.scrollHeight, 420)}px`
              }}
            />
            <small className="sx-any">
              Write in any language — Lumina understands it and makes the video in the language you
              pick.
            </small>
            <div className="sx-genres">
              <span className="sx-told">How it’s told</span>
              <div className="sx-fade" role="radiogroup" aria-label="How it is told">
                {list.map(([id, name]) => (
                  <button
                    key={id}
                    type="button"
                    className="sx-g"
                    role="radio"
                    aria-checked={angle === id}
                    onClick={() => setAngle(id)}
                  >
                    {name}
                  </button>
                ))}
              </div>
              <button type="button" className="sx-lc" onClick={() => setLongCon(true)}>
                <img src="/examples/ep13t.webp" alt="" />
                <span>
                  The Long Con
                  <small>ready-made series</small>
                </span>
                <i aria-hidden="true">›</i>
              </button>
            </div>
          </form>

          {source === 'question' && ideas.length ? (
            <div className="sx-try" aria-label="Ideas">
              <span>Try:</span>
              <div className="sx-fade">
                {ideas.slice(0, 4).map((x) => (
                  <button key={x} type="button" onClick={() => setText(x)}>
                    {x}
                  </button>
                ))}
              </div>
            </div>
          ) : null}

          <div className="sx-lab">
            <h2>Look</h2>
            <span>any look works with any way of telling</span>
          </div>
          <div
            className="sx-looks sx-fade"
            role="radiogroup"
            aria-label="Look"
            style={{ '--looks': LOOKS.length } as CSSProperties}
          >
            {LOOKS.map((l) => (
              <button
                key={l.id}
                type="button"
                role="radio"
                aria-checked={look === l.id}
                onClick={() => setPicked(l.id)}
              >
                <img src={l.pic} alt="" />
                {l.name}
              </button>
            ))}
          </div>

          <button
            type="button"
            className="sx-more"
            aria-expanded={more}
            onClick={() => setMore(!more)}
          >
            <span>
              More options
              <small>{more ? 'open, and it stays open next time' : summary}</small>
            </span>
            <i>{more ? 'Fewer ▴' : '▾'}</i>
          </button>

          {more ? (
            <div className="sx-adv">
              <section className="sx-panel" aria-label="More options">
                <div className="sx-grp">
                  <div className="sx-h">
                    <b>In the video</b>
                    <small>a narrator alone, or someone on screen who lives it</small>
                  </div>
                  <div className="sx-cast" role="radiogroup" aria-label="Who is on screen">
                    {(
                      [
                        ['none', 'Narrator only', 'no one on screen', null],
                        [
                          'stick',
                          'A stick-figure “you”',
                          'like Could You Survive?',
                          '/series/who/stick.webp',
                        ],
                        [
                          'library',
                          'Your character',
                          drawn.length ? 'from your Library' : 'none in your Library yet',
                          null,
                        ],
                      ] as const
                    ).map(([id, name, line, pic]) => (
                      <button
                        key={id}
                        type="button"
                        className="sx-who sx-host"
                        role="radio"
                        aria-checked={host === id}
                        disabled={id === 'library' && !drawn.length}
                        onClick={() => setHost(id)}
                      >
                        {pic ? (
                          <img className="sx-av" src={pic} alt="" />
                        ) : (
                          <span className="sx-av sx-ic">
                            <IconPerson />
                          </span>
                        )}
                        <span className="sx-t">
                          <b>{name}</b>
                          <small>{line}</small>
                        </span>
                      </button>
                    ))}
                  </div>
                  {host === 'library' ? (
                    <div className="sx-lib">
                      {drawn.map((x) => (
                        <button
                          key={x.id}
                          type="button"
                          aria-pressed={hostItem === x.id}
                          onClick={() => setHostItem(x.id)}
                        >
                          {x.views[0] ? <img src={assetUrl(x.views[0])} alt="" /> : null}
                          <small>{x.name}</small>
                        </button>
                      ))}
                    </div>
                  ) : null}
                </div>

                <div className="sx-three">
                  <div className="sx-grp">
                    <div className="sx-h">
                      <b>Voice</b>
                    </div>
                    <VoicePick
                      voices={t.voices}
                      value={t.told.voice}
                      language={t.told.language}
                      onPick={t.setVoice}
                    />
                  </div>
                  <div className="sx-grp">
                    <div className="sx-h">
                      <b>Language</b>
                    </div>
                    <div className="sx-line">
                      <Select
                        className="tk-selbtn"
                        label="Spoken in"
                        value={t.told.language}
                        groups={spoken(languages.data ?? [])}
                        onChange={t.setLanguage}
                      />
                      <Select
                        className="tk-selbtn"
                        label="Subtitles"
                        value={t.told.subtitles ?? 'none'}
                        groups={under}
                        onChange={(x) => t.setSubtitles(x === 'none' ? null : x)}
                      />
                    </div>
                    <Pick
                      label="How much detail"
                      value={detail ? 'more' : 'plain'}
                      options={[
                        ['plain', 'Plain words'],
                        ['more', 'More detail'],
                      ]}
                      onPick={(v) => setDetail(v === 'more')}
                    />
                  </div>
                  <div className="sx-grp">
                    <div className="sx-h">
                      <b>Pictures and length</b>
                    </div>
                    <Pick
                      label="Pictures"
                      value={motion}
                      options={[
                        ['stills', 'Stills'],
                        ['some', 'Mix'],
                      ]}
                      onPick={setMotion}
                    />
                    <Pick
                      label="Length"
                      value={String(seconds)}
                      options={[
                        ['30', '30 s'],
                        ['60', '60 s'],
                        ['90', '90 s'],
                      ]}
                      onPick={(v) => setSeconds(Number(v))}
                    />
                  </div>
                </div>

                <div className="sx-grp sx-sep">
                  <div className="sx-h">
                    <b>On screen</b>
                    <small>words that help it land</small>
                  </div>
                  <div className="sx-fade">
                    <button
                      type="button"
                      className="sx-g"
                      aria-checked={titles}
                      role="switch"
                      onClick={() => setTitles(!titles)}
                    >
                      {titles ? '✓ ' : ''}Titles and numbers
                    </button>
                  </div>
                </div>

                <div className="sx-foot">
                  <div className="sx-h">
                    <b>Series</b>
                    <small>the same way of telling, look and voice every episode</small>
                  </div>
                  <Pick
                    label="Series"
                    value={series ? 'series' : 'one'}
                    options={[
                      ['one', 'One video'],
                      ['series', 'Make a series'],
                    ]}
                    onPick={(v) => setSeries(v === 'series')}
                  />
                  {series ? (
                    <input
                      className="sx-in sx-name"
                      value={seriesName}
                      maxLength={80}
                      placeholder="Name your series"
                      aria-label="Series name"
                      onChange={(e) => setSeriesName(e.target.value)}
                    />
                  ) : null}
                </div>
              </section>

              <aside className="sx-plan" aria-label="Your plan">
                <span className="sx-plab">Your plan</span>
                <div className="sx-big">
                  <b>{total === null ? '…' : `~${total}`}</b>
                  <span>credits in all</span>
                </div>
                {p ? (
                  <div className="sx-bar" aria-hidden="true">
                    {own ? null : (
                      <i style={{ flex: p.research, background: 'var(--gold, #e6c58a)' }} />
                    )}
                    <i style={{ flex: p.write, background: '#fff' }} />
                    <i style={{ flex: p.board, background: 'rgba(255,255,255,0.42)' }} />
                    {moving ? (
                      <i style={{ flex: moving, background: 'rgba(255,255,255,0.3)' }} />
                    ) : null}
                    <i style={{ flex: p.finish, background: 'rgba(255,255,255,0.18)' }} />
                  </div>
                ) : null}
                <div className="sx-lines">
                  {own ? null : (
                    <div>
                      <span>
                        Facts <small>· now, with their sources</small>
                      </span>
                      <b>{p?.research ?? '…'}</b>
                    </div>
                  )}
                  <div>
                    <span>
                      Script <small>· {own ? 'now, your words kept' : 'you read it first'}</small>
                    </span>
                    <b>{p?.write ?? '…'}</b>
                  </div>
                  <div>
                    <span>Storyboard</span>
                    <b>{p?.board ?? '…'}</b>
                  </div>
                  <div>
                    <span>
                      Moving shots{' '}
                      <small>
                        ·{' '}
                        {motion === 'some'
                          ? `about ${Math.round(seconds * MIX_SHARE)} s`
                          : 'none, all stills'}
                      </small>
                    </span>
                    <b>{moving}</b>
                  </div>
                  <div>
                    <span>Video</span>
                    <b>{p?.finish ?? '…'}</b>
                  </div>
                </div>
                <div className="sx-bal">
                  <span>Paid step by step, as you go</span>
                  {have !== undefined ? (
                    <span>
                      You have <b>{have}</b>
                    </span>
                  ) : null}
                </div>
                {problemLine}
                {missing ? <small className="sx-miss">{missing}</small> : null}
                {button}
              </aside>
            </div>
          ) : (
            <div className="sx-end">
              {problemLine}
              <span className="sx-cost">
                {missing ??
                  (p && total !== null && first !== null
                    ? `${own ? 'Script' : 'Facts'} ${first} credits now · about ${total} in all`
                    : '')}
              </span>
              {button}
            </div>
          )}
        </>
      )}
    </div>
  )
}

/** The Long Con, a ready-made series: what it is, its pilot, and how to start one. */
function LongCon({ onOne, onSeries }: { onOne: () => void; onSeries: () => void }) {
  return (
    <section className="st-con" aria-label="The Long Con">
      <video src="/series/longcon.mp4?v=2" poster="/series/longcon.webp" controls playsInline />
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
