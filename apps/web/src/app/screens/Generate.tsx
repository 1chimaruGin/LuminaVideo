/**
 * Generate: make something new, rather than work on a video someone filmed.
 *
 * One screen, three faces: the Generate home (a question, the ask bar, six goals), a tool,
 * and what that tool is making. Which tool is in the address — `#/generate?tool=photo` — so a
 * reload, a link or the browser's back button lands on the same one.
 *
 * Every tool has the same shape on purpose: up to four numbered steps on the left, an example
 * of what you will get on the right, and the price on the one button that spends it. Someone
 * who has used one tool already knows how to use the next.
 */
import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'

import { assetUrl, downloadUrl } from '../../api/client'
import { messageOf, shortfallOf, shortfallSentence } from '../../api/errors'
import {
  useAdPrice,
  useRenders,
  useStartRender,
  useExplainerPacks,
  useExplainerPrice,
  useMakeExplainer,
  useAiImage,
  useAsk,
  useChannel,
  useComicPrice,
  useComicPages,
  useComicVideo,
  useCreation,
  useGeneratePhoto,
  useGenerateScript,
  useImagePrice,
  useEffectPrice,
  useMakeEffect,
  useProjects,
  usePictures,
  useScriptQuote,
  useShopAd,
  useStory,
  useStoryPrice,
  useTalkingAvatar,
  useTalkingQuote,
  useLibrary,
  useTariff,
  useUpload,
  useVoices,
} from '../../api/queries'
import type { VideoQuality } from '../../api/queries'
import { IconCheck, IconDownload, IconPlay, IconPlus, IconRefresh } from '../icons'
import type {
  EffectIn,
  ExplainerIn,
  LibraryItemOut,
  StoryIn,
  ToolAsked as Asked,
} from '@lumina/client'
import type { Studio } from '../live'
import { View } from '../Shell'
import { openProject } from '../steps'
import { LibraryCard, LibraryItemPage, LibraryShelf } from './Library'
import { startLane } from './Start'

type Tool =
  'photo' | 'script' | 'ad' | 'talk' | 'comic' | 'image' | 'story' | 'effect' | 'explainer'
type CatId = 'trends' | 'explain' | 'stories' | 'manga' | 'ads' | 'news' | 'learn'
type StoryKind = StoryIn['kind']
type StoryLook = NonNullable<StoryIn['look']>
type EffectId = EffectIn['effect']
type PackId = NonNullable<ExplainerIn['pack']>

const PICS = '/generate'

/** Where a kind leads: a tool, a written video of a kind, one of the Studio's own lanes, or
 *  nothing yet — a kind still being built says so rather than hiding. */
type Lead =
  | { tool: Exclude<Tool, 'story' | 'explainer'> }
  | { story: StoryKind; look: StoryLook }
  | { effect: EffectId }
  | { explain: PackId }
  | { lane: string }
  | { soon: true }

type Kind = {
  id: string
  name: string
  line: string
  pic: string
  pos?: string
  to: Lead
  //: A real example of what it makes, played on its card instead of the picture.
  clip?: string
}
type Category = {
  id: CatId
  name: string
  line: string
  pic: string
  pos?: string
  lede: string
  idea: string
  kinds: Kind[]
}

/** What creators make, in the order the home shows it. Each category is a set of kinds; each
 *  kind opens the one screen that makes it. */
const CATEGORIES: Category[] = [
  {
    id: 'trends',
    name: 'Trends & Fun',
    line: 'Glam, Earth zoom, more',
    pic: 'trends/glam',
    lede: 'What everyone is posting this week — with your photo in it.',
    idea: 'Describe it — “me spinning into a gold longyi”',
    kinds: [
      {
        id: 'glam',
        name: 'Longyi glam',
        line: 'A spin into a gold longyi',
        pic: 'trends/glam',
        clip: 'trends/glam',
        to: { effect: 'glam' },
      },
      {
        id: 'earth_zoom',
        name: 'Earth zoom out',
        line: 'From you to space, in one shot',
        pic: 'trends/earth_zoom',
        clip: 'trends/earth_zoom',
        to: { effect: 'earth_zoom' },
      },
      {
        id: 'old_photo',
        name: 'Old photo comes alive',
        line: 'Black-and-white to living colour',
        pic: 'trends/old_photo',
        clip: 'trends/old_photo',
        to: { effect: 'old_photo' },
      },
      {
        id: 'heart',
        name: 'Couple heart',
        line: 'Heads together, a heart for the camera',
        pic: 'trends/heart',
        clip: 'trends/heart',
        to: { effect: 'heart' },
      },
      {
        id: 'swap',
        name: 'Face swap',
        line: 'Your face in any scene',
        pic: 'swap',
        pos: '50% 25%',
        to: { effect: 'face_swap' },
      },
      {
        id: 'lipsync',
        name: 'Lip sync',
        line: 'Anyone sings your song',
        pic: 'lipsync',
        to: { effect: 'lipsync' },
      },
      {
        id: 'moves',
        name: 'Photo moves',
        line: 'Any photo, with a camera move',
        pic: 'bagan',
        to: { tool: 'photo' },
      },
      {
        id: 'figure',
        name: 'Action figure',
        line: 'You, boxed as a toy',
        pic: 'figure',
        pos: '50% 100%',
        to: { effect: 'figure' },
      },
      {
        id: 'image',
        name: 'AI picture',
        line: 'A picture from a sentence',
        pic: 'shwedagon',
        pos: '50% 40%',
        to: { tool: 'image' },
      },
    ],
  },
  {
    id: 'explain',
    name: 'Explainers',
    line: 'Space, history, science',
    pic: 'explain/space',
    lede: 'Real facts, checked first, over real moving footage — in a Burmese voice.',
    idea: 'Any topic — “how is gold refined?”',
    kinds: [
      {
        id: 'space',
        name: 'Space',
        line: 'Black holes, planets, scale',
        pic: 'explain/space',
        to: { explain: 'space' },
      },
      {
        id: 'how_made',
        name: 'How it’s made',
        line: 'Machines, factories, engineering',
        pic: 'explain/how_made',
        to: { explain: 'how_made' },
      },
      {
        id: 'chemistry',
        name: 'Chemistry',
        line: 'Reactions, up close',
        pic: 'explain/chemistry',
        to: { explain: 'chemistry' },
      },
      {
        id: 'history',
        name: 'History',
        line: 'Empires and turning points',
        pic: 'explain/history',
        to: { explain: 'history' },
      },
      {
        id: 'generals',
        name: 'Generals & kings',
        line: 'Great battles, before 1950',
        pic: 'explain/generals',
        to: { explain: 'generals' },
      },
      {
        id: 'dark_facts',
        name: 'Dark facts',
        line: 'True, eerie, unforgettable',
        pic: 'explain/dark_facts',
        to: { explain: 'dark_facts' },
      },
    ],
  },
  {
    id: 'stories',
    name: 'Stories',
    line: 'Real, told like a film',
    pic: 'trends/heart',
    lede: 'Tell it. Lumina writes it, films it and voices it — real-looking, never cartoon.',
    idea: 'Your story — “the day my father came home”',
    kinds: [
      {
        id: 'true',
        name: 'Real story',
        line: 'Real people, real places, cinematic',
        pic: 'trends/heart',
        to: { story: 'true', look: 'cinematic' },
      },
    ],
  },
  {
    id: 'manga',
    name: 'Manga & Comics',
    line: 'Recaps, read-alouds',
    pic: 'manga_action',
    lede: 'Recap a film, read a manga aloud, bring a comic to life.',
    idea: 'Name the movie or manga, or describe it',
    kinds: [
      {
        id: 'movie',
        name: 'Movie recap',
        line: 'A whole film, in minutes',
        pic: 'swap',
        pos: '50% 30%',
        to: { lane: 'recap' },
      },
      {
        id: 'drama',
        name: 'Drama recap',
        line: 'Every episode, caught up',
        pic: 'lipsync',
        to: { lane: 'recap' },
      },
      {
        id: 'manga',
        name: 'Manga read-aloud',
        line: 'Pages, voiced and moving',
        pic: 'manga_bw',
        pos: '50% 80%',
        to: { tool: 'comic' },
      },
      {
        id: 'webtoon',
        name: 'Webtoon',
        line: 'Scroll comics, as video',
        pic: 'manga_action',
        to: { tool: 'comic' },
      },
      {
        id: 'anime',
        name: 'Anime edit',
        line: 'Your photo, in anime',
        pic: 'anime_girl',
        to: { effect: 'anime' },
      },
      {
        id: 'own',
        name: 'Your own comic',
        line: 'Drawings come to life',
        pic: 'anime_market',
        to: { tool: 'comic' },
      },
    ],
  },
  {
    id: 'ads',
    name: 'Ads',
    line: 'Products and promos',
    pic: 'ad_coffee',
    lede: 'Ads that sell, from the photos you already have.',
    idea: 'Your product and offer — “tea leaf salad, 20% off”',
    kinds: [
      {
        id: 'product',
        name: 'Product ad',
        line: 'Product photos → an ad',
        pic: 'ad_coffee',
        to: { tool: 'ad' },
      },
      {
        id: 'presenter',
        name: 'Talking presenter',
        line: 'Mya says your offer',
        pic: 'presenter',
        pos: '50% 18%',
        to: { tool: 'talk' },
      },
      {
        id: 'promo',
        name: 'Sale & promo',
        line: 'Written for you, voiced',
        pic: 'ad_coffee',
        to: { story: 'promo', look: 'cinematic' },
      },
      {
        id: 'review',
        name: 'Creator review',
        line: 'Someone reviews your product',
        pic: 'ugc',
        pos: '50% 30%',
        to: { soon: true },
      },
      {
        id: 'photo',
        name: 'Product photo',
        line: 'A phone snap, made studio',
        pic: 'ad_thanaka',
        pos: '50% 70%',
        to: { effect: 'product_photo' },
      },
      {
        id: 'moves',
        name: 'Product moves',
        line: 'Your product photo, moving',
        pic: 'ad_mohinga',
        to: { tool: 'photo' },
      },
    ],
  },
  {
    id: 'news',
    name: 'News & How-to',
    line: 'News and tutorials',
    pic: 'presenter',
    pos: '50% 20%',
    lede: 'Give the facts or the steps. Lumina writes it, voices it and captions it.',
    idea: 'What happened, or what you teach — “how to make mohinga”',
    kinds: [
      {
        id: 'news',
        name: 'News in 60 s',
        line: 'The facts, then why it matters',
        pic: 'market',
        to: { story: 'news', look: 'news' },
      },
      {
        id: 'explainer',
        name: 'Explainer',
        line: 'One question, answered',
        pic: 'shwedagon',
        pos: '50% 40%',
        to: { story: 'explainer', look: 'documentary' },
      },
      {
        id: 'top5',
        name: 'Top 5',
        line: 'A countdown, best last',
        pic: 'ubein',
        to: { story: 'top5', look: 'cinematic' },
      },
      {
        id: 'anchor',
        name: 'News presenter',
        line: 'A presenter reads it',
        pic: 'presenter',
        pos: '50% 18%',
        to: { tool: 'talk' },
      },
      {
        id: 'tutorial',
        name: 'Tutorial',
        line: 'Step by step',
        pic: 'ugc',
        pos: '50% 30%',
        to: { story: 'tutorial', look: 'documentary' },
      },
      {
        id: 'tips',
        name: 'Tips',
        line: 'Short and useful',
        pic: 'man',
        pos: '50% 25%',
        to: { story: 'tips', look: 'cinematic' },
      },
      {
        id: 'recipe',
        name: 'Recipe',
        line: 'The dish, then the steps',
        pic: 'ad_mohinga',
        to: { story: 'recipe', look: 'cinematic' },
      },
      {
        id: 'teacher',
        name: 'Teacher presenter',
        line: 'A presenter teaches it',
        pic: 'presenter',
        pos: '50% 18%',
        to: { tool: 'talk' },
      },
    ],
  },
]

//: The Studio's own lanes, for a video the creator filmed.
const OWN = [
  ['subtitle_only', 'Subtitles'],
  ['dub', 'Dub'],
  ['recap', 'Recap'],
  ['clip_long_video', 'Clips'],
] as const

/** `lib`: the library — `shelf`, a new `person` or `place`, or one item by its id. */
type Route = { cat: CatId | null; kind: string | null; tool: Tool | null; lib?: string | null }

function routeFromHash(): Route {
  const q = new URLSearchParams(window.location.hash.split('?')[1] ?? '')
  const cat = q.get('cat') as CatId | null
  const tool = q.get('tool') as Tool | null
  return {
    cat: cat && CATEGORIES.some((c) => c.id === cat) ? cat : null,
    kind: q.get('kind'),
    tool:
      tool &&
      ['photo', 'script', 'ad', 'talk', 'comic', 'image', 'story', 'effect', 'explainer'].includes(
        tool,
      )
        ? tool
        : null,
    lib: q.get('lib'),
  }
}

function hashFor(r: Route): string {
  const q = new URLSearchParams()
  if (r.cat) q.set('cat', r.cat)
  if (r.kind) q.set('kind', r.kind)
  if (r.tool) q.set('tool', r.tool)
  if (r.lib) q.set('lib', r.lib)
  const tail = q.toString()
  return tail ? `#/generate?${tail}` : '#/generate'
}

/** Where what Ask set up opens: an explainer or a trend inside its own category, with its
 *  kind; every other tool on its own. */
function askedRoute(a: Asked): Route {
  if (a.tool === 'explainer')
    return { cat: 'explain', kind: a.kind || 'how_made', tool: 'explainer' }
  if (a.tool === 'trend') return { cat: 'trends', kind: a.kind || 'glam', tool: 'effect' }
  return { cat: null, kind: null, tool: a.tool as Tool }
}

/**
 * One step up inside Generate — a tool to its category, a category or the library to the
 * Generate home, a library item to the library — for the header's back arrow, which otherwise
 * knows only the Studio's screens and would leave Generate altogether. False at the Generate
 * home itself, where back means leaving.
 */
export function generateUp(): boolean {
  const r = routeFromHash()
  const home: Route = { cat: null, kind: null, tool: null }
  const next: Route | null = r.lib
    ? r.lib === 'shelf'
      ? home
      : { ...home, lib: 'shelf' }
    : r.tool
      ? r.cat
        ? { ...home, cat: r.cat }
        : home
      : r.cat
        ? home
        : null
  if (!next) return false
  try {
    window.history.pushState({ screen: 'generate', projectId: null }, '', hashFor(next))
    window.dispatchEvent(new PopStateEvent('popstate'))
  } catch {
    return false
  }
  return true
}

//: What Ask Lumina set up, read by the tool it opened: its starting words and its note.
const AskedCtx = createContext<Asked | null>(null)
//: Where a tool was opened from, for its breadcrumb: Generate / Ads / Product ad.
const TrailCtx = createContext<{ cat: Category | null; home: () => void; up: () => void } | null>(
  null,
)

export function Generate({ s }: { s: Studio }) {
  const [route, setRoute] = useState<Route>(routeFromHash)
  const [asked, setAsked] = useState<Asked | null>(null)
  //: A picture made here, carried into Photo to video by "Make it move".
  const [handoff, setHandoff] = useState<Picked | null>(null)

  //: The browser's back walks the same path: tool, category, home.
  useEffect(() => {
    const onPop = () => setRoute(routeFromHash())
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

  const go = (next: Route, from: Asked | null = null) => {
    if (!next.tool) setHandoff(null)
    setAsked(from)
    setRoute(next)
    try {
      window.history.pushState({ screen: 'generate', projectId: null }, '', hashFor(next))
    } catch {
      /* a sandboxed frame can refuse; the screen still changes */
    }
  }
  const home = () => go({ cat: null, kind: null, tool: null })
  const open = (next: Tool | null, from: Asked | null = null) =>
    go({ cat: route.cat, kind: null, tool: next }, from)
  const cat = CATEGORIES.find((c) => c.id === route.cat) ?? null
  const up = () => (cat ? go({ cat: cat.id, kind: null, tool: null }) : home())

  //: A kind leads to its tool, its writer, or one of the Studio's lanes.
  const pick = (c: Category, k: Kind) => {
    const to = k.to
    if ('tool' in to) go({ cat: c.id, kind: k.id, tool: to.tool })
    else if ('story' in to) go({ cat: c.id, kind: k.id, tool: 'story' })
    else if ('effect' in to) go({ cat: c.id, kind: k.id, tool: 'effect' })
    else if ('explain' in to) go({ cat: c.id, kind: k.id, tool: 'explainer' })
    else if ('lane' in to) {
      startLane(s, to.lane)
      s.go('recipe')
    }
  }

  const tool = route.tool
  const kind = cat?.kinds.find((k) => k.id === route.kind) ?? null
  const library = (lib: string) => go({ cat: null, kind: null, tool: null, lib })
  const page = (() => {
    if (route.lib === 'shelf')
      return <LibraryShelf onHome={home} onNew={library} onOpen={library} />
    if (route.lib)
      return (
        <LibraryItemPage
          key={route.lib}
          s={s}
          which={route.lib}
          onHome={home}
          onShelf={() => library('shelf')}
          onMade={library}
        />
      )
    if (tool === 'photo') return <PhotoToVideo s={s} onHome={up} initial={handoff} />
    if (tool === 'script') return <ScriptToVideo s={s} onHome={up} />
    if (tool === 'ad') return <ShopAd s={s} onHome={up} />
    if (tool === 'comic') return <ComicToVideo s={s} onHome={up} />
    if (tool === 'talk') return <TalkingAvatar s={s} onHome={up} />
    if (tool === 'effect' && kind && 'effect' in kind.to)
      return (
        <EffectTool
          key={kind.id}
          s={s}
          title={kind.name}
          effect={kind.to.effect}
          onHome={up}
          onMove={(picked) => {
            setHandoff(picked)
            go({ cat: route.cat, kind: null, tool: 'photo' })
          }}
        />
      )
    if (tool === 'explainer' && kind && 'explain' in kind.to)
      return <ExplainerTool key={kind.id} s={s} kind={kind} pack={kind.to.explain} onHome={up} />
    if (tool === 'story' && kind && 'story' in kind.to)
      return (
        <StorySetup
          key={kind.id}
          s={s}
          kind={kind}
          story={kind.to.story}
          look={kind.to.look}
          onHome={up}
        />
      )
    if (tool === 'image')
      return (
        <AiImage
          s={s}
          onHome={up}
          onMove={(picked) => {
            setHandoff(picked)
            open('photo')
          }}
        />
      )
    return null
  })()
  return (
    <TrailCtx.Provider value={{ cat, home, up }}>
      <AskedCtx.Provider value={asked}>
        {page ??
          (cat ? (
            <CategoryPage
              cat={cat}
              onHome={home}
              onPick={(k) => pick(cat, k)}
              onAsked={(from) => go(askedRoute(from), from)}
            />
          ) : (
            <GenerateHome
              s={s}
              onLibrary={library}
              onCat={(c) => go({ cat: c, kind: null, tool: null })}
              onAsk={(from) => go(askedRoute(from), from)}
            />
          ))}
      </AskedCtx.Provider>
    </TrailCtx.Provider>
  )
}

// ------------------------------------------------------------------ home

/** The ask bar's send: one round button inside the bar, as a message is sent in a chat. */
function Send({
  busy = false,
  disabled = false,
  label,
}: {
  busy?: boolean
  disabled?: boolean
  label: string
}) {
  return (
    <button
      className="mk-send"
      type="submit"
      disabled={busy || disabled}
      aria-label={label}
      title={label}
    >
      {busy ? (
        <span className="mk-spin" />
      ) : (
        <svg
          viewBox="0 0 20 20"
          width="18"
          height="18"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <path d="M10 15.5v-11M5 9l5-5 5 5" />
        </svg>
      )}
    </button>
  )
}

/** Ask Lumina's mark: on the Ask bar, and beside what Ask set up. */
function Spark() {
  return (
    <svg
      className="mk-spark"
      width="18"
      height="18"
      viewBox="0 0 20 20"
      fill="none"
      aria-hidden="true"
    >
      <path
        d="M10 2.8l1.6 4.4 4.4 1.6-4.4 1.6L10 14.8l-1.6-4.4L4 8.8l4.4-1.6z"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinejoin="round"
      />
    </svg>
  )
}

function GenerateHome({
  s,
  onCat,
  onAsk,
  onLibrary,
}: {
  s: Studio
  onLibrary: (lib: string) => void
  onCat: (c: CatId) => void
  onAsk: (from: Asked) => void
}) {
  const [ask, setAsk] = useState('')
  const reading = useAsk()
  const projects = useProjects()
  const recent = [...(projects.data ?? [])]
    .sort((a, b) => b.created_at.localeCompare(a.created_at))
    .slice(0, 3)
  //: Ask reads the words and opens the one tool that makes them, filled in. Nothing is
  //: made or charged here: the tool shows its price, and the creator presses Generate.
  const go = async () => {
    const text = ask.trim()
    if (!text) return
    const asked = await reading.mutateAsync(text)
    onAsk(asked)
  }

  return (
    <View wide>
      <div className="mk-home">
        <div className="mk-home-head">
          <h1 className="mk-q">What do you make?</h1>
          <form
            className="mk-ask"
            onSubmit={(e) => {
              e.preventDefault()
              void go()
            }}
          >
            <Spark />
            <input
              value={ask}
              onChange={(e) => setAsk(e.target.value)}
              placeholder={
                window.matchMedia('(max-width: 520px)').matches
                  ? 'Describe your idea'
                  : 'Or describe your idea — Lumina sets it up'
              }
              aria-label="Ask Lumina"
            />
            <Send busy={reading.isPending} label="Ask" />
          </form>
        </div>
        {reading.error ? <p className="mk-err">{messageOf(reading.error)}</p> : null}

        <div className="mk-cats">
          {CATEGORIES.map((c) => (
            <button key={c.id} className="mk-cat" onClick={() => onCat(c.id)}>
              <img
                src={`${PICS}/${c.pic}.jpg`}
                alt=""
                style={c.pos ? { objectPosition: c.pos } : undefined}
              />
              <span className="mk-cat-text">
                <b>{c.name}</b>
                <small>{c.line}</small>
              </span>
            </button>
          ))}
        </div>

        <div className="mk-pair">
          <div className="mk-own">
            <span className="mk-own-pic">
              <img src={`${PICS}/podcast.jpg`} alt="" />
            </span>
            <span className="mk-own-text">
              <b>Your own video</b>
              <small>Vlogs, podcasts, talks — something you filmed</small>
            </span>
            <span className="mk-own-links">
              {OWN.map(([id, name]) => (
                <button
                  key={id}
                  onClick={() => {
                    startLane(s, id)
                    s.go('recipe')
                  }}
                >
                  {name}
                </button>
              ))}
            </span>
          </div>
          <LibraryCard onOpen={() => onLibrary('shelf')} onNew={() => onLibrary('person')} />
        </div>

        <Samples />

        {recent.length ? (
          <div className="mk-recent">
            <span>Continue</span>
            {recent.map((p) => (
              <button
                key={p.id}
                onClick={() => openProject(s, p.id, p.recipe, Boolean(p.exported?.length))}
              >
                <span className="mk-recent-pic">
                  {p.poster_asset_id ? (
                    <img
                      src={assetUrl(p.poster_asset_id)}
                      alt=""
                      onError={(e) => e.currentTarget.remove()}
                    />
                  ) : null}
                </span>
                <span>
                  <b>{p.title}</b>
                  <small>{new Date(p.created_at).toLocaleDateString()}</small>
                </span>
              </button>
            ))}
          </div>
        ) : null}
      </div>
    </View>
  )
}

// ------------------------------------------------------------------ samples

/** Videos Lumina made, chosen as the best so far — exported as any creator's would be. */
const SAMPLES = [
  {
    id: 'glam',
    title: 'Longyi glam',
    kind: 'Trend',
    group: 'trend',
    href: '#/generate?cat=trends&kind=glam&tool=effect',
  },
  {
    id: 'earth',
    title: 'Earth zoom out',
    kind: 'Trend',
    group: 'trend',
    href: '#/generate?cat=trends&kind=earth_zoom&tool=effect',
  },
  {
    id: 'blackhole',
    title: 'How big is a black hole?',
    kind: 'Explainer',
    group: 'explainer',
    href: '#/generate?cat=explain&kind=space&tool=explainer',
  },
  {
    id: 'steel',
    title: 'How is steel made?',
    kind: 'Explainer',
    group: 'explainer',
    href: '#/generate?cat=explain&kind=how_made&tool=explainer',
  },
] as const

/**
 * What Lumina makes, shown rather than said: real videos, playing quietly; one tapped plays
 * with its sound, with the way to make one like it beside it.
 */
function Samples({ kinds }: { kinds?: readonly string[] }) {
  const shown = kinds ? SAMPLES.filter((x) => kinds.includes(x.group)) : SAMPLES
  const [open, setOpen] = useState<(typeof SAMPLES)[number] | null>(null)
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(null)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open])
  if (!shown.length) return null
  return (
    <section className="mk-samples" aria-label="Made with Lumina">
      <div className="mk-samples-head">
        <h2>Made with Lumina</h2>
        <small>Real examples, made in Lumina — tap one to watch with sound</small>
      </div>
      <div className="mk-samples-row">
        {shown.map((x) => (
          <button key={x.id} type="button" className="mk-sample" onClick={() => setOpen(x)}>
            <span className="mk-sample-vid">
              <video
                src={`${PICS}/samples/${x.id}.mp4`}
                poster={`${PICS}/samples/${x.id}.jpg`}
                autoPlay
                muted
                loop
                playsInline
                preload="metadata"
              />
              <span className="mk-sample-play" aria-hidden="true">
                <IconPlay size={14} />
              </span>
            </span>
            <span className="mk-sample-text">
              <small>{x.kind}</small>
              <b>{x.title}</b>
            </span>
          </button>
        ))}
      </div>
      {open ? (
        <div
          className="mk-watch"
          role="dialog"
          aria-label={open.title}
          onClick={() => setOpen(null)}
        >
          <div className="mk-watch-box" onClick={(e) => e.stopPropagation()}>
            <video
              src={`${PICS}/samples/${open.id}.mp4`}
              poster={`${PICS}/samples/${open.id}.jpg`}
              autoPlay
              controls
              playsInline
            />
            <div className="mk-watch-side">
              <small>{open.kind}</small>
              <h3>{open.title}</h3>
              <p>
                {open.group === 'trend'
                  ? 'Made in Lumina from one photo — five seconds of real-looking video.'
                  : 'Made in Lumina from one topic: real moving shots, a Burmese voice, music.'}
              </p>
              <a className="btn primary" href={open.href}>
                Make one like this
              </a>
              <button type="button" className="btn" onClick={() => setOpen(null)}>
                Close
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </section>
  )
}

// ------------------------------------------------------------------ a category

function CategoryPage({
  cat,
  onHome,
  onPick,
  onAsked,
}: {
  cat: Category
  onHome: () => void
  onPick: (k: Kind) => void
  onAsked: (from: Asked) => void
}) {
  const [idea, setIdea] = useState('')
  const reading = useAsk()
  //: The idea box opens the category's first written kind with the idea already in it; a
  //: category without one (Manga · Comic · Movie) opens its first kind that is ready.
  const first =
    cat.kinds.find((k) => 'story' in k.to || 'explain' in k.to) ??
    cat.kinds.find((k) => !('soon' in k.to))
  return (
    <View wide>
      <section className="mk-cat-hero">
        <img
          src={`${PICS}/${cat.pic}.jpg`}
          alt=""
          style={cat.pos ? { objectPosition: cat.pos } : undefined}
        />
        <div className="mk-cat-hero-in">
          <nav className="mk-crumb" aria-label="Breadcrumb">
            <button onClick={onHome}>Generate</button>
            <span aria-hidden="true">/</span>
            <b>{cat.name}</b>
          </nav>
          <h1>{cat.name}</h1>
          <p>{cat.lede}</p>
          <form
            className="mk-ask"
            onSubmit={async (e) => {
              e.preventDefault()
              if (!first) return
              //: Explainers and trends each have kinds: Ask picks the one the idea is — gold
              //: refined is How it's made, not Space — and stays in this category.
              if (cat.id === 'explain' || cat.id === 'trends') {
                const asked = await reading.mutateAsync(idea.trim()).catch(() => null)
                if (asked && askedRoute(asked).cat === cat.id) return onAsked(asked)
              }
              try {
                sessionStorage.setItem('lumina.idea', idea.trim())
              } catch {
                /* the idea is only a convenience */
              }
              onPick(first)
            }}
          >
            <Spark />
            <input
              value={idea}
              onChange={(e) => setIdea(e.target.value)}
              placeholder={cat.idea}
              aria-label="Your idea"
            />
            <Send busy={reading.isPending} disabled={!idea.trim()} label="Start" />
          </form>
        </div>
      </section>
      <div className="mk-kinds-wrap">
        <h2 className="mk-kinds-h">Or pick a kind</h2>
        <div className={`mk-kinds n${cat.kinds.length}`}>
          {cat.kinds.map((k) => {
            const soon = 'soon' in k.to
            return (
              <button
                key={k.id}
                className="mk-kind"
                onClick={() => (soon ? undefined : onPick(k))}
                aria-disabled={soon}
              >
                {k.clip ? (
                  <video
                    src={`${PICS}/${k.clip}.mp4`}
                    poster={`${PICS}/${k.pic}.jpg`}
                    autoPlay
                    muted
                    loop
                    playsInline
                    preload="metadata"
                  />
                ) : (
                  <img
                    src={`${PICS}/${k.pic}.jpg`}
                    alt=""
                    style={k.pos ? { objectPosition: k.pos } : undefined}
                  />
                )}
                {soon ? <span className="mk-coming">Coming</span> : null}
                <span className="mk-cat-text">
                  <b>{k.name}</b>
                  <small>{k.line}</small>
                </span>
              </button>
            )
          })}
        </div>
      </div>
      {cat.id === 'trends' ? <Samples kinds={['trend']} /> : null}
    </View>
  )
}

// ------------------------------------------------------------------ the shared tool shape

/**
 * The bar every tool ends with, kept in view at the bottom: what it costs on the left, the
 * one button on the right. When the button cannot be pressed yet, the line under the price
 * says what is missing rather than leaving a grey button to explain itself.
 */
export function Foot({
  s,
  price,
  note,
  missing,
  short,
  error,
  busy,
  label,
  busyLabel,
  onGo,
}: {
  s: Studio
  price: string
  note: string
  missing: string | null
  short: ReturnType<typeof shortfallOf>
  error: unknown
  busy: boolean
  label: string
  busyLabel: string
  onGo: () => void
}) {
  return (
    <>
      <span className="mk-cost">
        <b>
          <i aria-hidden="true" />
          {price}
        </b>
        <small className={missing && !short ? 'need' : undefined}>
          {short ? shortfallSentence(short) : (missing ?? note)}
        </small>
      </span>
      <span className="mk-acts">
        {short ? (
          <button className="btn" onClick={() => s.go('credits')}>
            Add credits
          </button>
        ) : null}
        <button className="btn primary" disabled={Boolean(missing) || busy} onClick={onGo}>
          {busy ? busyLabel : label}
        </button>
      </span>
      {error && !short ? <p className="mk-err">{messageOf(error)}</p> : null}
    </>
  )
}

export function ToolPage({
  title,
  line,
  onHome,
  crumb,
  steps,
  example,
  foot,
}: {
  title: string
  line: string
  onHome: () => void
  /** A step between Generate and this page that is not a category — the library. */
  crumb?: { name: string; onClick: () => void }
  steps: ReactNode
  example: ReactNode
  foot: ReactNode
}) {
  const note = useContext(AskedCtx)?.note
  const trail = useContext(TrailCtx)
  //: The action bar is drawn over the steps only while it is pinned there; resting at the end
  //: of the form it is just a line and a row, not a dark slab. A marker just past it says
  //: which: out of view means the bar is standing in for its place.
  const end = useRef<HTMLSpanElement>(null)
  const [pinned, setPinned] = useState(false)
  useEffect(() => {
    const el = end.current
    if (!el || typeof IntersectionObserver === 'undefined') return
    const seen = new IntersectionObserver(([entry]) => setPinned(!entry?.isIntersecting))
    seen.observe(el)
    return () => seen.disconnect()
  }, [])
  return (
    <View wide>
      <div className="mk-tool">
        <section className="mk-form">
          <nav className="mk-crumb" aria-label="Breadcrumb">
            <button onClick={trail?.home ?? onHome}>Generate</button>
            {crumb ? (
              <>
                <span aria-hidden="true">/</span>
                <button onClick={crumb.onClick}>{crumb.name}</button>
              </>
            ) : trail?.cat ? (
              <>
                <span aria-hidden="true">/</span>
                <button onClick={trail.up}>{trail.cat.name}</button>
              </>
            ) : null}
            <span aria-hidden="true">/</span>
            <b>{title}</b>
          </nav>
          <h1 className="mk-title">{title}</h1>
          <p className="mk-line">{line}</p>
          {note ? (
            <p className="mk-note" role="status">
              <Spark />
              {note}
            </p>
          ) : null}
          <ol className="mk-steps">{steps}</ol>
          <div className={`mk-foot${pinned ? ' pinned' : ''}`}>{foot}</div>
          <span ref={end} className="mk-foot-end" aria-hidden="true" />
        </section>
        <section className="mk-example" aria-label="What you will get">
          {example}
        </section>
      </div>
    </View>
  )
}

export function Step({
  n,
  title,
  done,
  aside,
  children,
}: {
  n: number
  title: string
  done?: boolean
  aside?: string
  children: ReactNode
}) {
  return (
    <li className={`mk-step${done ? ' done' : ''}`} data-step={n}>
      <div className="mk-step-body">
        <span className="mk-step-title">
          {title}
          {aside ? <small>{aside}</small> : null}
        </span>
        {children}
      </div>
    </li>
  )
}

export function Seg<T extends string>({
  value,
  options,
  onChange,
  label,
}: {
  value: T
  options: readonly (readonly [T, string, boolean?])[]
  onChange: (v: T) => void
  label: string
}) {
  return (
    <div className="mk-seg" role="radiogroup" aria-label={label}>
      {options.map(([v, name, disabled]) => (
        <button
          key={v}
          role="radio"
          aria-checked={v === value}
          className={v === value ? 'on' : ''}
          disabled={disabled}
          onClick={() => onChange(v)}
        >
          {name}
        </button>
      ))}
    </div>
  )
}

// ------------------------------------------------------------------ a written video

//: How each look reads as a picture, for the picker.
const LOOK_PICS: Record<StoryLook, [string, string, string?]> = {
  dark: ['Dark film', 'horror', '40% 50%'],
  cinematic: ['Cinematic', 'inle', '50% 30%'],
  anime: ['Anime', 'anime_inle'],
  watercolour: ['Watercolour', 'watercolour'],
  old_film: ['Old film', 'old_family'],
  bright: ['Bright', 'anime_market'],
  news: ['News', 'market'],
  documentary: ['Documentary', 'shwedagon'],
  manga: ['Manga', 'manga_bw'],
}
const LOOK_POOL: Record<CatId, StoryLook[]> = {
  //: Real-looking only: a story here is filmed, never drawn.
  stories: ['cinematic', 'documentary', 'dark', 'old_film'],
  explain: ['cinematic', 'documentary'],
  manga: ['manga', 'anime', 'cinematic', 'dark'],
  trends: ['cinematic', 'anime', 'bright', 'documentary'],
  ads: ['cinematic', 'bright', 'anime', 'documentary'],
  news: ['news', 'documentary', 'cinematic', 'anime'],
  learn: ['documentary', 'cinematic', 'bright', 'anime'],
}
//: A line in the example's caption, in the voice of the category.
const SAMPLE: Record<CatId, string> = {
  stories: 'ညသန်းခေါင်ကျော်တော့ မီးအိမ်လေး တစ်ခုတည်းသာ လင်းနေတယ်…',
  manga: 'ခဏနေဦး!',
  trends: 'သင်္ကြန် ရောက်ပြီ!',
  explain: 'ကမ္ဘာကြီးကို ညှစ်လိုက်ရင် ပဲစေ့လောက်ပဲ ကျန်မယ်',
  ads: 'ဒီအပတ် ၂၀% လျှော့',
  news: 'ယနေ့ သတင်း — အဓိက အချက် သုံးချက်',
  learn: 'အဆင့် ၁ — ပစ္စည်းတွေ ပြင်ဆင်ပါ',
}

function StorySetup({
  s,
  kind,
  story,
  look: firstLook,
  onHome,
}: {
  s: Studio
  kind: Kind
  story: StoryKind
  look: StoryLook
  onHome: () => void
}) {
  const make = useStory()
  const channel = useChannel()
  const trail = useContext(TrailCtx)
  const catId: CatId = trail?.cat?.id ?? 'stories'
  //: An idea typed on the category page arrives here, once.
  const [text, setText] = useState(() => {
    try {
      const seeded = sessionStorage.getItem('lumina.idea') ?? ''
      sessionStorage.removeItem('lumina.idea')
      return seeded
    } catch {
      return ''
    }
  })
  const [mode, setMode] = useState<'write' | 'own'>('write')
  const [look, setLook] = useState<StoryLook>(firstLook)
  const [seconds, setSeconds] = useState<30 | 60 | 180>(catId === 'news' ? 30 : 60)
  const [aspect, setAspect] = useState<'9:16' | '16:9'>('9:16')
  const [voice, setVoice] = useState<string | null>(null)
  const [told, setTold] = useState<Told | null>(null)
  //: Written for them: in the language chosen, else the channel's. Their own words: in theirs.
  const tongue: Told =
    mode === 'write'
      ? (told ?? toldOf(channel.data?.language))
      : /[\u1000-\u109f]/.test(text)
        ? 'my'
        : toldOf(channel.data?.language)
  const voices = useVoices(tongue)
  const choices = (voices.data ?? []).filter((v) => !v.unavailable).slice(0, 4)
  const chosen = voice && choices.some((v) => v.id === voice) ? voice : (choices[0]?.id ?? null)
  const written = useStoryPrice(seconds, chosen)
  //: Characters and places from the library, drawn the same in every scene they are in.
  const [cast, setCast] = useState<string[]>([])
  const library = useLibrary()
  const ready = (library.data ?? []).filter((x) => x.state === 'ready' && x.views[0])
  const toggleCast = (id: string) =>
    setCast((now) => (now.includes(id) ? now.filter((x) => x !== id) : [...now, id].slice(0, 6)))
  const own = useScriptQuote(mode === 'own' ? text : '', chosen)
  const price = mode === 'write' ? written.data?.price : own.data?.price
  const short = shortfallOf(make.error)
  const looks = [firstLook, ...LOOK_POOL[catId].filter((l) => l !== firstLook)].slice(0, 4)
  const lengths: (readonly [string, string])[] =
    catId === 'news'
      ? [
          ['30', '30 s'],
          ['60', '1 min'],
        ]
      : [
          ['60', '1 min'],
          ['180', '3 min'],
        ]

  const start = async () => {
    const out = await make.mutateAsync({
      kind: story,
      idea: mode === 'write' ? text.trim() : '',
      script: mode === 'own' ? text.trim() : '',
      look,
      cast,
      language: mode === 'write' ? tongue : null,
      voice_id: chosen,
      aspect,
      seconds,
    })
    s.setProjectId(out.project_id)
    s.go('board')
  }

  const [lookName, lookPic, lookPos] = LOOK_PICS[look]
  return (
    <ToolPage
      title={kind.name}
      line={
        mode === 'write'
          ? 'Give an idea. Lumina writes it, draws the scenes, voices it and captions it.'
          : 'Your words, as written. Lumina draws the scenes, voices them and captions them.'
      }
      onHome={onHome}
      steps={
        <>
          <Step n={1} title="Your story" done={Boolean(text.trim())}>
            <Seg
              label="Who writes it"
              value={mode}
              onChange={setMode}
              options={
                [
                  ['write', 'Write it for me'],
                  ['own', 'I have my words'],
                ] as const
              }
            />
            <textarea
              className="mk-input mk-text"
              rows={mode === 'write' ? 3 : 6}
              value={text}
              maxLength={mode === 'write' ? 600 : 8000}
              onChange={(e) => setText(e.target.value)}
              placeholder={
                mode === 'write'
                  ? (trail?.cat?.idea ?? 'Your idea')
                  : 'Paste your words — each sentence becomes a scene.'
              }
              aria-label={mode === 'write' ? 'Your idea' : 'Your words'}
            />
            {mode === 'write' ? (
              <Seg
                label="Told in"
                value={tongue}
                onChange={setTold}
                options={TOLD.map(([id, name]) => [id, name] as const)}
              />
            ) : null}
          </Step>
          <Step
            n={2}
            title="Who's in it, and where"
            aside={cast.length ? `${cast.length} picked` : 'From your library'}
          >
            <CastPicker
              items={ready}
              picked={cast}
              onToggle={toggleCast}
              onNew={(kind) => {
                try {
                  sessionStorage.setItem('lumina.idea', text)
                } catch {
                  /* not kept */
                }
                window.location.hash = `#/generate?lib=${kind}`
              }}
            />
          </Step>
          <Step n={2} title="Look" aside={lookName}>
            <div className="mk-looks" role="radiogroup" aria-label="Look">
              {looks.map((id) => {
                const [name, pic, pos] = LOOK_PICS[id]
                return (
                  <button
                    key={id}
                    role="radio"
                    aria-checked={look === id}
                    className={look === id ? 'on' : ''}
                    onClick={() => setLook(id)}
                  >
                    <span className="mk-look-pic">
                      <img
                        src={`${PICS}/${pic}.jpg`}
                        alt=""
                        style={pos ? { objectPosition: pos } : undefined}
                      />
                      {look === id ? (
                        <span className="mk-tick">
                          <IconCheck size={12} />
                        </span>
                      ) : null}
                    </span>
                    {name}
                  </button>
                )
              })}
            </div>
          </Step>
          <Step n={3} title="Voice, length and shape">
            <div className="mk-row">
              {choices.length ? (
                <Seg
                  label="Voice"
                  value={chosen ?? choices[0]!.id}
                  onChange={setVoice}
                  options={choices.map((v) => [v.id, v.name || v.character] as const)}
                />
              ) : null}
              {mode === 'write' ? (
                <Seg
                  label="Length"
                  value={String(seconds) as '30' | '60' | '180'}
                  onChange={(v) => setSeconds(Number(v) as 30 | 60 | 180)}
                  options={lengths as readonly (readonly ['30' | '60' | '180', string])[]}
                />
              ) : null}
              <Seg
                label="Shape"
                value={aspect}
                onChange={setAspect}
                options={
                  [
                    ['9:16', 'TikTok 9:16'],
                    ['16:9', 'YouTube 16:9'],
                  ] as const
                }
              />
            </div>
          </Step>
        </>
      }
      foot={
        <Foot
          s={s}
          price={
            price !== undefined && text.trim()
              ? `${mode === 'write' ? 'About ' : ''}${price} credits`
              : 'Priced by length'
          }
          note="Nothing is spent yet. You read the story and see the exact price before it is drawn."
          missing={
            text.trim()
              ? null
              : mode === 'write'
                ? 'Give an idea to start'
                : 'Paste your words to start'
          }
          short={short}
          error={make.error}
          busy={make.isPending}
          label={mode === 'write' ? 'Write it' : 'Continue'}
          busyLabel={mode === 'write' ? 'Writing it…' : 'Setting it up…'}
          onGo={() => void start()}
        />
      }
      example={
        <>
          <span className="mk-tag">Example · {lookName}</span>
          <div className={`mk-phone shape-${aspect.replace(':', 'x')}`}>
            <img
              src={`${PICS}/${lookPic}.jpg`}
              alt=""
              style={lookPos ? { objectPosition: lookPos } : undefined}
            />
            <span className="mk-cap">{SAMPLE[catId]}</span>
          </div>
        </>
      }
    />
  )
}

/** Faces from the library, tapped to put them in the video: people first, then places. */
function CastPicker({
  items,
  picked,
  onToggle,
  onNew,
}: {
  items: LibraryItemOut[]
  picked: string[]
  onToggle: (id: string) => void
  onNew: (kind: 'person' | 'place') => void
}) {
  const row = (kind: 'person' | 'place') => (
    <div className={`mk-pick${kind === 'place' ? ' places' : ''}`}>
      {items
        .filter((x) => x.kind === kind)
        .map((x) => {
          const on = picked.includes(x.id)
          return (
            <button
              key={x.id}
              type="button"
              className={on ? 'on' : ''}
              aria-pressed={on}
              onClick={() => onToggle(x.id)}
            >
              <span className="p">
                <img src={assetUrl(x.views[0]!)} alt="" />
                {on ? (
                  <em>
                    <IconCheck size={11} />
                  </em>
                ) : null}
              </span>
              {x.name}
            </button>
          )
        })}
      <button type="button" className="add" onClick={() => onNew(kind)}>
        <span className="p">
          <IconPlus size={16} />
        </span>
        {kind === 'person' ? 'New person' : 'New place'}
      </button>
    </div>
  )
  return (
    <>
      {row('person')}
      {row('place')}
      <small className="mk-hint">
        Picked ones look the same in every scene they are in. None picked: every scene is drawn
        fresh.
      </small>
    </>
  )
}

/** The languages a story can be told in, each by its own name. The idea can be in any. */
type Told = NonNullable<StoryIn['language']>
const TOLD: [Told, string][] = [
  ['my', 'မြန်မာ'],
  ['en', 'English'],
  ['th', 'ไทย'],
  ['ja', '日本語'],
  ['ko', '한국어'],
  ['zh', '中文'],
]
function toldOf(language: string | undefined): Told {
  return TOLD.find(([id]) => id === language)?.[0] ?? 'my'
}

// ------------------------------------------------------------------ the trend tools

type Clip = { id: string; url: string; name: string; ms: number }

//: What each effect is, said once: its line, what it needs, its example, and whether it ends
//: as a picture (that can then move) or a finished video.
const EFFECTS: Record<
  EffectId,
  {
    line: string
    example: string
    pos?: string
    picture: boolean
    face?: boolean
    //: A real example clip, played where the picture would be.
    clip?: string
    //: What the photo should be, for the trends that make video from it.
    hint?: string
    //: Made on Gemini whatever is picked: the one model that dresses people as Burmese.
    burmese?: boolean
  }
> = {
  glam: {
    line: 'One spin, and you are in a shimmering gold longyi.',
    example: 'trends/glam',
    clip: 'trends/glam',
    picture: false,
    face: true,
    hint: 'One person, waist-up or head to toe',
    burmese: true,
  },
  earth_zoom: {
    line: 'The camera flies up from you to your city, your country, and space.',
    example: 'trends/earth_zoom',
    clip: 'trends/earth_zoom',
    picture: false,
    face: true,
    hint: 'You outside, with sky above you',
  },
  old_photo: {
    line: 'An old black-and-white photo turns to living colour and smiles.',
    example: 'trends/old_photo',
    clip: 'trends/old_photo',
    picture: false,
    face: true,
    hint: 'An old printed photo, scanned or photographed',
  },
  heart: {
    line: 'The two of you lean in and make a heart for the camera.',
    example: 'trends/heart',
    clip: 'trends/heart',
    picture: false,
    face: true,
    hint: 'A photo of the two of you together',
  },
  figure: {
    line: 'Your photo, boxed as a collectible toy.',
    example: 'figure',
    pos: '50% 90%',
    picture: true,
  },
  anime: { line: 'Your photo, redrawn in anime.', example: 'anime_girl', picture: true },
  product_photo: {
    line: 'A phone snap of your product becomes a studio shot.',
    example: 'ad_thanaka',
    pos: '50% 70%',
    picture: true,
  },
  face_swap: {
    line: 'Your face, in any scene.',
    example: 'swap',
    pos: '50% 25%',
    picture: true,
    face: true,
  },
  dance: {
    line: 'Your photo copies the moves from any dance video.',
    example: 'dance',
    picture: false,
    face: true,
  },
  lipsync: {
    line: 'Your video says new words — lips in sync.',
    example: 'lipsync',
    picture: false,
    face: true,
  },
}
//: Scenes to put a face into, when the creator has none of their own.
const SCENES = [
  ['swap', 'Action hero', '50% 25%'],
  ['presenter', 'Presenter', '50% 18%'],
  ['lipsync', 'On stage', ''],
  ['bullet', 'Mid-air', '50% 30%'],
] as const

async function uploadPicture(upload: ReturnType<typeof useUpload>, pic: string): Promise<string> {
  const blob = await (await fetch(`${PICS}/${pic}.jpg`)).blob()
  return (await upload.mutateAsync(new File([blob], `${pic}.jpg`, { type: 'image/jpeg' }))).asset_id
}

function EffectTool({
  s,
  title,
  effect,
  onHome,
  onMove,
}: {
  s: Studio
  title: string
  effect: EffectId
  onHome: () => void
  onMove: (picked: Picked) => void
}) {
  const spec = EFFECTS[effect]
  const upload = useUpload()
  const make = useMakeEffect()
  const channel = useChannel()
  const [picture, setPicture] = useState<Picked | null>(null)
  const [face, setFace] = useState<Picked | null>(null)
  const [scenePic, setScenePic] = useState<string>(SCENES[0][0])
  const [video, setVideo] = useState<Clip | null>(null)
  const [words, setWords] = useState('')
  const [voice, setVoice] = useState<string | null>(null)
  const [consent, setConsent] = useState(false)
  const [quality, setQuality] = useState<VideoQuality>('standard')
  const [made, setMade] = useState<{ projectId: string; sceneId: string } | null>(null)
  const voices = useVoices(/[\u1000-\u109f]/.test(words) ? 'my' : channel.data?.language || 'my')
  const choices = (voices.data ?? []).filter((v) => !v.unavailable).slice(0, 4)
  const chosen = voice ?? choices[0]?.id ?? null
  const price = useEffectPrice(
    effect,
    video?.id ?? null,
    words,
    effect === 'lipsync' ? chosen : null,
    quality,
  )
  //: A trend's video can be made at either quality — but a Burmese costume only on Gemini.
  const pickQuality = Boolean(spec.clip) && !spec.burmese
  const short = shortfallOf(make.error)

  const add = async (file: File | undefined, set: (p: Picked) => void) => {
    if (!file) return
    const local = URL.createObjectURL(file)
    try {
      const out = await upload.mutateAsync(file)
      set({ id: out.asset_id, url: local, name: file.name })
    } catch {
      URL.revokeObjectURL(local)
    }
  }
  const addVideo = async (file: File | undefined) => {
    if (!file) return
    const local = URL.createObjectURL(file)
    try {
      const out = await upload.mutateAsync(file)
      setVideo({ id: out.asset_id, url: local, name: file.name, ms: out.duration_ms ?? 0 })
    } catch {
      URL.revokeObjectURL(local)
    }
  }

  const missing =
    effect === 'face_swap'
      ? !face
        ? 'Add a photo of the face'
        : null
      : effect === 'dance'
        ? !picture
          ? 'Add a photo of who dances'
          : !video
            ? 'Add the dance video'
            : null
        : effect === 'lipsync'
          ? !video
            ? 'Add the video'
            : !words.trim()
              ? 'Write what they say'
              : null
          : !picture
            ? 'Add a photo to start'
            : null
  const needsConsent = Boolean(spec.face)
  const blocked = missing ?? (needsConsent && !consent ? 'Tick the permission box' : null)

  const start = async () => {
    const scene = effect === 'face_swap' ? await uploadPicture(upload, scenePic) : undefined
    const out = await make.mutateAsync({
      effect,
      picture_asset_id: effect === 'face_swap' ? scene : (picture?.id ?? null),
      face_asset_id: face?.id ?? null,
      video_asset_id: video?.id ?? null,
      words: words.trim(),
      voice_id: effect === 'lipsync' ? chosen : null,
      consent: needsConsent ? consent : false,
      quality: pickQuality ? quality : 'standard',
    })
    setMade({ projectId: out.project_id, sceneId: out.scene_id! })
  }

  if (made && spec.picture) {
    return (
      <Pictures
        projectId={made.projectId}
        aspect="9:16"
        prompt={spec.line}
        title={title}
        onAgain={() => {
          setMade(null)
          void start()
        }}
        onEdit={() => setMade(null)}
        onMove={onMove}
        onHome={onHome}
      />
    )
  }
  if (made) {
    return (
      <Made
        s={s}
        projectId={made.projectId}
        sceneId={made.sceneId}
        still={picture?.url ?? `${PICS}/${spec.example}.jpg`}
        aspect="9:16"
        what={title}
        tool={title}
        sound={effect === 'lipsync'}
        onAgain={() => setMade(null)}
        onHome={onHome}
      />
    )
  }

  const photoSlot = (
    label: string,
    value: Picked | null,
    set: (p: Picked) => void,
    hint: string,
    n = 1,
  ) => (
    <Step n={n} title={label} done={Boolean(value)}>
      {value ? (
        <div className="mk-picked">
          <img src={value.url} alt="" />
          <span>
            <b>{value.name}</b>
            <label className="mk-replace">
              Replace
              <input
                type="file"
                accept="image/*"
                hidden
                onChange={(e) => void add(e.target.files?.[0], set)}
              />
            </label>
          </span>
        </div>
      ) : (
        <label className="mk-drop">
          <IconPlus size={18} />
          <span>{upload.isPending ? 'Adding…' : label}</span>
          <small>{hint}</small>
          <input
            type="file"
            accept="image/*"
            hidden
            onChange={(e) => void add(e.target.files?.[0], set)}
          />
        </label>
      )}
    </Step>
  )
  const videoSlot = (label: string, hint: string) => (
    <Step
      n={2}
      title={label}
      done={Boolean(video)}
      aside={video ? `${Math.round(video.ms / 1000)} s` : undefined}
    >
      {video ? (
        <div className="mk-picked">
          <video src={video.url} muted playsInline />
          <span>
            <b>{video.name}</b>
            <label className="mk-replace">
              Replace
              <input
                type="file"
                accept="video/*"
                hidden
                onChange={(e) => void addVideo(e.target.files?.[0])}
              />
            </label>
          </span>
        </div>
      ) : (
        <label className="mk-drop">
          <IconPlus size={18} />
          <span>{upload.isPending ? 'Adding…' : label}</span>
          <small>{hint}</small>
          <input
            type="file"
            accept="video/*"
            hidden
            onChange={(e) => void addVideo(e.target.files?.[0])}
          />
        </label>
      )}
    </Step>
  )

  return (
    <ToolPage
      title={title}
      line={spec.line}
      onHome={onHome}
      steps={
        <>
          {effect === 'face_swap' ? (
            <>
              {photoSlot('Your face', face, setFace, 'One face, looking at the camera')}
              <Step n={2} title="The scene" aside={SCENES.find((x) => x[0] === scenePic)?.[1]}>
                <div className="mk-looks" role="radiogroup" aria-label="Scene">
                  {SCENES.map(([pic, name, pos]) => (
                    <button
                      key={pic}
                      role="radio"
                      aria-checked={scenePic === pic}
                      className={scenePic === pic ? 'on' : ''}
                      onClick={() => setScenePic(pic)}
                    >
                      <span className="mk-look-pic">
                        <img
                          src={`${PICS}/${pic}.jpg`}
                          alt=""
                          style={pos ? { objectPosition: pos } : undefined}
                        />
                        {scenePic === pic ? (
                          <span className="mk-tick">
                            <IconCheck size={12} />
                          </span>
                        ) : null}
                      </span>
                      {name}
                    </button>
                  ))}
                </div>
              </Step>
            </>
          ) : effect === 'dance' ? (
            <>
              {photoSlot('Who dances', picture, setPicture, 'One person, head to toe')}
              {videoSlot('The moves', 'A dance video, up to 10 seconds')}
            </>
          ) : effect === 'lipsync' ? (
            <>
              {videoSlot('Your video', 'One face, talking or singing, up to 30 seconds')}
              <Step n={3} title="What they say" done={Boolean(words.trim())}>
                <textarea
                  className="mk-input mk-text"
                  rows={3}
                  value={words}
                  maxLength={600}
                  onChange={(e) => setWords(e.target.value)}
                  placeholder="မင်္ဂလာပါ — the new words, in any language"
                  aria-label="What they say"
                />
                {choices.length ? (
                  <Seg
                    label="Voice"
                    value={chosen ?? choices[0]!.id}
                    onChange={setVoice}
                    options={choices.map((v) => [v.id, v.name || v.character] as const)}
                  />
                ) : null}
              </Step>
            </>
          ) : (
            photoSlot(
              'Your photo',
              picture,
              setPicture,
              spec.hint ??
                (effect === 'product_photo'
                  ? 'The product, on its own'
                  : 'One person, clearly lit'),
            )
          )}
          {pickQuality ? (
            <div className="mk-quality">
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
          ) : spec.burmese ? (
            <p className="mk-quality">
              <small>Made on the one model that draws a real Burmese longyi.</small>
            </p>
          ) : null}
          {needsConsent ? (
            <label className="mk-consent">
              <input
                type="checkbox"
                checked={consent}
                onChange={(e) => setConsent(e.target.checked)}
              />
              <span>The faces are mine, or I have permission from the people in them.</span>
            </label>
          ) : null}
          {upload.error ? <p className="mk-err">{messageOf(upload.error)}</p> : null}
        </>
      }
      foot={
        <Foot
          s={s}
          price={price.data ? `${price.data.price} credits` : '…'}
          note={
            spec.picture
              ? 'A picture you can then make move'
              : spec.clip
                ? `5 seconds of real-looking video · ${pickQuality && quality === 'premium' ? 'about three minutes' : 'about a minute'} · a failed one is refunded`
                : 'About a minute or two · a failed one is refunded'
          }
          missing={blocked}
          short={short}
          error={make.error}
          busy={make.isPending || upload.isPending}
          label="Generate"
          busyLabel="Starting…"
          onGo={() => void start()}
        />
      }
      example={
        <>
          <span className="mk-tag">Example</span>
          <div className="mk-phone shape-9x16">
            {spec.clip ? (
              <video
                src={`${PICS}/${spec.clip}.mp4`}
                poster={`${PICS}/${spec.example}.jpg`}
                autoPlay
                muted
                loop
                playsInline
              />
            ) : (
              <img
                src={`${PICS}/${spec.example}.jpg`}
                alt=""
                style={spec.pos ? { objectPosition: spec.pos } : undefined}
              />
            )}
          </div>
        </>
      }
    />
  )
}

// ------------------------------------------------------------------ Explainers

//: Real explainers made in Lumina, played as a pack's example; the rest show their cover.
const EXPLAINER_EXAMPLES: Partial<Record<PackId, string>> = {
  space: 'samples/blackhole',
  how_made: 'samples/steel',
}

/**
 * An explainer: a topic, looked up and written into three or four lines, each spoken over a
 * real moving shot. Nothing is spent here — the next screen shows the lines, where the facts
 * came from and the exact price, and "Make it" is what spends.
 */
function ExplainerTool({
  s,
  kind,
  pack,
  onHome,
}: {
  s: Studio
  kind: Kind
  pack: PackId
  onHome: () => void
}) {
  const channel = useChannel()
  const language = channel.data?.language || 'my'
  const packs = useExplainerPacks()
  const ideas = packs.data?.find((p) => p.id === pack)?.ideas ?? []
  const askedTopic = useContext(AskedCtx)?.prompt ?? ''
  const [topic, setTopic] = useState(() => {
    try {
      const seeded = sessionStorage.getItem('lumina.idea') ?? ''
      sessionStorage.removeItem('lumina.idea')
      return seeded || askedTopic
    } catch {
      return askedTopic
    }
  })
  const voices = useVoices(language)
  const choices = (voices.data ?? []).filter((v) => !v.unavailable).slice(0, 4)
  const [voice, setVoice] = useState<string | null>(null)
  const chosen = voice ?? choices.find((v) => v.id === 'Charon')?.id ?? choices[0]?.id ?? null
  const price = useExplainerPrice(language, chosen)
  const make = useMakeExplainer()

  const start = async () => {
    const out = await make.mutateAsync({
      topic: topic.trim(),
      pack,
      language: language as ExplainerIn['language'],
      voice_id: chosen,
    })
    s.setProjectId(out.project_id)
    s.go('board')
  }

  return (
    <ToolPage
      title={kind.name}
      line="Lumina looks the facts up, writes 15–20 seconds, films each line as real moving footage and voices it in Burmese."
      onHome={onHome}
      steps={
        <>
          <Step n={1} title="Topic" done={Boolean(topic.trim())}>
            <input
              className="mk-input"
              value={topic}
              maxLength={300}
              onChange={(e) => setTopic(e.target.value)}
              placeholder={ideas[0] ? `e.g. ${ideas[0]}` : 'Your topic'}
              aria-label="Topic"
            />
            {ideas.length ? (
              <div className="mk-ideas" aria-label="Ideas">
                {ideas.map((idea) => (
                  <button
                    key={idea}
                    type="button"
                    className={topic === idea ? 'on' : ''}
                    onClick={() => setTopic(idea)}
                  >
                    {idea}
                  </button>
                ))}
              </div>
            ) : null}
          </Step>
          {choices.length ? (
            <Step n={2} title="Voice" done>
              <Seg
                label="Voice"
                value={chosen ?? choices[0]!.id}
                onChange={setVoice}
                options={choices.map((v) => [v.id, v.name || v.character] as const)}
              />
            </Step>
          ) : null}
        </>
      }
      foot={
        <Foot
          s={s}
          price={price.data ? `About ${price.data.price} credits` : '…'}
          note="Nothing is spent yet: you see the lines, their sources and the exact price first."
          missing={topic.trim() ? null : 'Pick or type a topic'}
          short={shortfallOf(make.error)}
          error={make.error}
          busy={make.isPending}
          label="Write it"
          busyLabel="Looking it up…"
          onGo={() => void start()}
        />
      }
      example={
        <>
          <span className="mk-tag">Example</span>
          <div className="mk-phone shape-9x16">
            {EXPLAINER_EXAMPLES[pack] ? (
              <video
                src={`${PICS}/${EXPLAINER_EXAMPLES[pack]}.mp4`}
                poster={`${PICS}/${EXPLAINER_EXAMPLES[pack]}.jpg`}
                autoPlay
                muted
                loop
                playsInline
              />
            ) : (
              <img src={`${PICS}/${kind.pic}.jpg`} alt="" />
            )}
          </div>
        </>
      }
    />
  )
}

// ------------------------------------------------------------------ Photo to video

const MOVES = [
  ['push_in', 'Push in', 'Moves in slowly'],
  ['pull_back', 'Pull back', 'Opens out'],
  ['pan', 'Pan', 'Glides across'],
  ['orbit', 'Orbit', 'Circles a little'],
  ['rise', 'Rise', 'Lifts up'],
  ['handheld', 'Handheld', 'A slight, natural shake'],
] as const
type Move = (typeof MOVES)[number][0]
type Shape = '9:16' | '1:1' | '16:9'

type Picked = { id: string; url: string; name: string }

function PhotoToVideo({
  s,
  onHome,
  initial,
}: {
  s: Studio
  onHome: () => void
  initial?: Picked | null
}) {
  const upload = useUpload()
  const make = useGeneratePhoto()
  const tariff = useTariff()
  const [photo, setPhoto] = useState<Picked | null>(initial ?? null)
  const [move, setMove] = useState<Move>('push_in')
  const askedPrompt = useContext(AskedCtx)?.prompt ?? ''
  const [prompt, setPrompt] = useState(askedPrompt)
  const [quality, setQuality] = useState<'standard' | 'premium'>('standard')
  const [seconds, setSeconds] = useState<5 | 10>(5)
  const [aspect, setAspect] = useState<Shape>('9:16')
  const [made, setMade] = useState<{ projectId: string; sceneId: string } | null>(null)

  const price =
    quality === 'premium'
      ? (tariff.data?.scene_finish_premium ?? 60) * (seconds / 5)
      : (tariff.data?.scene_finish ?? 15)
  const moveLine = MOVES.find((m) => m[0] === move)?.[2] ?? ''

  const pick = async (file: File | undefined) => {
    if (!file) return
    const local = URL.createObjectURL(file)
    try {
      const out = await upload.mutateAsync(file)
      setPhoto({ id: out.asset_id, url: local, name: file.name })
    } catch {
      URL.revokeObjectURL(local)
    }
  }

  const start = async () => {
    if (!photo) return
    const out = await make.mutateAsync({
      photo_asset_id: photo.id,
      move,
      prompt,
      quality,
      seconds: quality === 'premium' ? seconds : 5,
      aspect,
    })
    if (out.scene_id) setMade({ projectId: out.project_id, sceneId: out.scene_id })
  }

  if (made && photo) {
    return (
      <Made
        s={s}
        projectId={made.projectId}
        sceneId={made.sceneId}
        still={photo.url}
        aspect={aspect}
        what={`Photo to video · ${MOVES.find((m) => m[0] === move)?.[1]} · ${quality === 'premium' ? seconds : 5} s`}
        onAgain={() => setMade(null)}
        onHome={onHome}
        tool="Photo to video"
      />
    )
  }

  const short = shortfallOf(make.error)

  return (
    <ToolPage
      title="Photo to video"
      line="Any photo comes to life with a camera move."
      onHome={onHome}
      steps={
        <>
          <Step n={1} title="Your photo" done={Boolean(photo)}>
            {photo ? (
              <div className="mk-picked">
                <img src={photo.url} alt="" />
                <span>
                  <b>{photo.name}</b>
                  <label className="mk-replace">
                    Replace
                    <input
                      type="file"
                      accept="image/*"
                      hidden
                      onChange={(e) => void pick(e.target.files?.[0])}
                    />
                  </label>
                </span>
              </div>
            ) : (
              <label className="mk-drop">
                <IconPlus size={18} />
                <span>{upload.isPending ? 'Adding your photo…' : 'Add a photo'}</span>
                <small>JPG or PNG · one clear subject works best</small>
                <input
                  type="file"
                  accept="image/*"
                  hidden
                  onChange={(e) => void pick(e.target.files?.[0])}
                />
              </label>
            )}
            {upload.error ? <p className="mk-err">{messageOf(upload.error)}</p> : null}
          </Step>
          <Step n={2} title="Camera move" aside={moveLine}>
            <div className="mk-moves" role="radiogroup" aria-label="Camera move">
              {MOVES.map(([id, name]) => (
                <button
                  key={id}
                  role="radio"
                  aria-checked={move === id}
                  className={move === id ? 'on' : ''}
                  onClick={() => setMove(id)}
                >
                  {/* Only the chosen move moves: six thumbnails in motion at once is noise. */}
                  <span className="mk-move-pic">
                    <img
                      className={move === id ? `mv-${id}` : undefined}
                      src={photo?.url ?? `${PICS}/bagan.jpg`}
                      alt=""
                    />
                  </span>
                  {name}
                </button>
              ))}
            </div>
          </Step>
          <Step n={3} title="Anything that should move?" aside="optional">
            <input
              className="mk-input"
              value={prompt}
              maxLength={400}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="e.g. balloons drift slowly, mist moves"
            />
          </Step>
          <Step n={4} title="Quality, length and shape">
            <div className="mk-row">
              <Seg
                label="Quality"
                value={quality}
                onChange={(q) => {
                  setQuality(q)
                  if (q === 'standard') setSeconds(5)
                }}
                options={
                  [
                    ['standard', 'Standard'],
                    ['premium', 'Premium'],
                  ] as const
                }
              />
              <Seg
                label="Length"
                value={String(seconds) as '5' | '10'}
                onChange={(v) => setSeconds(Number(v) as 5 | 10)}
                options={
                  [
                    ['5', '5 s'],
                    ['10', '10 s', quality !== 'premium'],
                  ] as const
                }
              />
              <Seg
                label="Shape"
                value={aspect}
                onChange={setAspect}
                options={
                  [
                    ['9:16', '9:16'],
                    ['1:1', '1:1'],
                    ['16:9', '16:9'],
                  ] as const
                }
              />
            </div>
          </Step>
        </>
      }
      foot={
        <Foot
          s={s}
          price={`${price} credits`}
          note="About a minute · a failed one is refunded"
          missing={photo ? null : 'Add a photo to start'}
          short={short}
          error={make.error}
          busy={make.isPending || upload.isPending}
          label="Generate"
          busyLabel="Starting…"
          onGo={() => void start()}
        />
      }
      example={
        <>
          <span className="mk-tag">{photo ? 'Your photo, moving' : 'Example'}</span>
          <div className={`mk-phone shape-${aspect.replace(':', 'x')}`}>
            <img className={`mv-${move}`} src={photo?.url ?? `${PICS}/bagan.jpg`} alt="" />
          </div>
          <span className="mk-under">
            {MOVES.find((m) => m[0] === move)?.[1]} · slow and smooth
          </span>
        </>
      }
    />
  )
}

// ------------------------------------------------------------------ making it, then ready

/**
 * Download, as an export: the clip with Lumina's mark — or the creator's logo, or nothing, as
 * their Identity kit says — exactly as every video Lumina exports carries it. The raw clip
 * had no mark at all. An export like any other, so it is priced on the button.
 */
function MarkedDownload({
  projectId,
  aspect,
  title,
}: {
  projectId: string
  aspect: Shape
  title: string
}) {
  const renders = useRenders(projectId)
  const start = useStartRender(projectId)
  const [asked, setAsked] = useState(false)
  const rows = renders.data ?? []
  const ready = rows.find(
    (r) => r.aspect === aspect && r.status === 'ready' && !r.stale && r.asset_id,
  )
  const working = rows.some(
    (r) => r.aspect === aspect && r.status !== 'ready' && r.status !== 'failed',
  )
  //: Asked for and now made: it downloads by itself, as the button promised.
  useEffect(() => {
    if (asked && ready?.asset_id) {
      window.location.href = downloadUrl(ready.asset_id, title)
      setAsked(false)
    }
  }, [asked, ready, title])
  const short = shortfallOf(start.error)
  if (ready?.asset_id && !asked)
    return (
      <a className="btn primary block" href={downloadUrl(ready.asset_id, title)}>
        <IconDownload size={16} /> Download
      </a>
    )
  return (
    <>
      <button
        type="button"
        className="btn primary block"
        disabled={asked || working || start.isPending}
        onClick={() => {
          setAsked(true)
          if (!working) start.mutate({ aspects: [aspect] }, { onError: () => setAsked(false) })
        }}
      >
        <IconDownload size={16} />
        {asked || working ? 'Preparing your video…' : 'Download · 2 credits'}
      </button>
      {short ? (
        <p className="mk-err">{shortfallSentence(short)}</p>
      ) : start.error ? (
        <p className="mk-err">{messageOf(start.error)}</p>
      ) : null}
    </>
  )
}

function Made({
  s,
  projectId,
  sceneId,
  still,
  aspect,
  what,
  tool,
  sound = false,
  onAgain,
  onHome,
}: {
  s: Studio
  projectId: string
  sceneId: string
  still: string
  aspect: Shape
  what: string
  tool: string
  /** Its sound is the point (a talking head): shown ready to play with sound, not muted. */
  sound?: boolean
  onAgain: () => void
  onHome: () => void
}) {
  const creation = useCreation(projectId, sceneId)
  const scene = creation.data?.scene ?? null
  const state = scene?.state ?? 'preview_ready'
  const clip = state === 'final' ? scene?.final_asset_id : null
  const failed = state === 'failed'
  const title = useMemo(() => `${tool} ${new Date().toISOString().slice(0, 10)}`, [tool])

  return (
    <View wide>
      <div className="mk-made">
        <section className="mk-stage">
          <div
            className={`mk-phone big shape-${aspect.replace(':', 'x')}${clip ? '' : ' waiting'}`}
          >
            {clip ? (
              sound ? (
                <video src={assetUrl(clip)} poster={still} playsInline controls />
              ) : (
                <video src={assetUrl(clip)} autoPlay loop muted playsInline controls />
              )
            ) : (
              <>
                <img src={still} alt="" />
                {failed ? null : (
                  <span className="mk-wait" role="status">
                    <span className="mk-spin" aria-hidden="true" />
                    Making your video…
                    <small>About a minute. You can leave — it will be in Your videos.</small>
                  </span>
                )}
              </>
            )}
          </div>
        </section>
        <aside className="mk-side">
          <nav className="mk-crumb" aria-label="Breadcrumb">
            <button onClick={onHome}>Generate</button>
            <span aria-hidden="true">/</span>
            <button onClick={onAgain}>{tool}</button>
          </nav>
          {clip ? (
            <span className="mk-ready">
              <IconCheck size={14} /> Ready to post
            </span>
          ) : failed ? (
            <span className="mk-failed">
              That one did not work — your credits are back.{scene?.error ? ` ${scene.error}` : ''}
            </span>
          ) : (
            <span className="mk-making">Making it</span>
          )}
          <h1 className="mk-title">{what}</h1>
          {failed && scene?.error ? <p className="mk-line">{scene.error}</p> : null}

          {clip ? (
            <>
              <MarkedDownload projectId={projectId} aspect={aspect} title={title} />
              <div className="mk-two">
                <button
                  className="btn"
                  onClick={() => {
                    s.setProjectId(projectId)
                    s.go('board')
                  }}
                >
                  Edit in Studio
                </button>
                <button className="btn" onClick={onAgain}>
                  <IconRefresh size={15} /> Make another
                </button>
              </div>
            </>
          ) : failed ? (
            <button className="btn primary block" onClick={onAgain}>
              Try again
            </button>
          ) : (
            <p className="mk-line">The page updates by itself when it is ready.</p>
          )}
        </aside>
      </div>
    </View>
  )
}

// ------------------------------------------------------------------ Video from a script

const LOOKS = [
  ['cinematic', 'Cinematic', 'inle', '50% 30%'],
  ['anime', 'Anime', 'anime_inle', ''],
  ['documentary', 'Documentary', 'shwedagon', ''],
  ['old_film', 'Old film', 'old_family', ''],
] as const
type Look = (typeof LOOKS)[number][0]

/** Burmese by its letters; anything else is read as English until more languages are offered. */
function languageOf(text: string): string {
  return /[\u1000-\u109f]/.test(text) ? 'my' : 'en'
}

function ScriptToVideo({ s, onHome }: { s: Studio; onHome: () => void }) {
  const make = useGenerateScript()
  const asked = useContext(AskedCtx)
  const [script, setScript] = useState(asked?.script ?? '')
  const [look, setLook] = useState<Look>('cinematic')
  const [aspect, setAspect] = useState<'9:16' | '16:9'>('9:16')
  const [voice, setVoice] = useState<string | null>(null)
  const language = languageOf(script)
  const voices = useVoices(language)
  const choices = (voices.data ?? []).filter((v) => !v.unavailable).slice(0, 4)
  const chosen = voice ?? choices[0]?.id ?? null
  const quote = useScriptQuote(script, chosen)
  const ready = !!script.trim() && !!quote.data && !quote.isError
  const short = shortfallOf(make.error)

  const start = async () => {
    const out = await make.mutateAsync({
      script,
      look,
      aspect,
      voice_id: chosen,
    })
    s.setProjectId(out.project_id)
    s.go('board')
  }

  return (
    <ToolPage
      title="Video from a script"
      line="Paste your script. Lumina makes the scenes, the voice and the captions."
      onHome={onHome}
      steps={
        <>
          <Step
            n={1}
            title="Your script"
            done={ready}
            aside={
              ready && quote.data
                ? `${quote.data.lines} ${quote.data.lines === 1 ? 'scene' : 'scenes'} · about ${quote.data.seconds} s`
                : undefined
            }
          >
            <textarea
              className="mk-input mk-text"
              rows={6}
              value={script}
              onChange={(e) => setScript(e.target.value)}
              placeholder="Paste or write your script. Each sentence becomes a scene."
              aria-label="Your script"
            />
          </Step>
          <Step n={2} title="Look">
            <div className="mk-looks" role="radiogroup" aria-label="Look">
              {LOOKS.map(([id, name, pic, pos]) => (
                <button
                  key={id}
                  role="radio"
                  aria-checked={look === id}
                  className={look === id ? 'on' : ''}
                  onClick={() => setLook(id)}
                >
                  <span className="mk-look-pic">
                    <img
                      src={`${PICS}/${pic}.jpg`}
                      alt=""
                      style={pos ? { objectPosition: pos } : undefined}
                    />
                    {look === id ? (
                      <span className="mk-tick">
                        <IconCheck size={12} />
                      </span>
                    ) : null}
                  </span>
                  {name}
                </button>
              ))}
            </div>
          </Step>
          <Step n={3} title="Voice and format">
            <div className="mk-row">
              {choices.length ? (
                <Seg
                  label="Voice"
                  value={voice ?? choices[0]!.id}
                  onChange={setVoice}
                  options={choices.map((v) => [v.id, v.name || v.character] as const)}
                />
              ) : null}
              <Seg
                label="Format"
                value={aspect}
                onChange={setAspect}
                options={
                  [
                    ['9:16', 'TikTok 9:16'],
                    ['16:9', 'YouTube 16:9'],
                  ] as const
                }
              />
            </div>
          </Step>
        </>
      }
      foot={
        <Foot
          s={s}
          price={ready && quote.data ? `${quote.data.price} credits` : 'Priced as you write'}
          note="The storyboard and its voice. You check every scene before paying for motion."
          missing={
            script.trim() ? (ready ? null : 'Reading your script…') : 'Paste your script to start'
          }
          short={short}
          error={make.error}
          busy={make.isPending}
          label="Make my video"
          busyLabel="Making the scenes…"
          onGo={() => void start()}
        />
      }
      example={
        <>
          <span className="mk-tag">Example</span>
          <div className={`mk-phone shape-${aspect.replace(':', 'x')}`}>
            <img src={`${PICS}/${LOOKS.find((l) => l[0] === look)![2]}.jpg`} alt="" />
            <span className="mk-cap">
              {script.split(/(?<=[.!?\u104b])/)[0]?.trim() || 'လွန်ခဲ့တဲ့ နှစ်ပေါင်းများစွာက…'}
            </span>
          </div>
          <div className="mk-scenes" aria-hidden="true">
            {['inle', 'ubein', 'market', 'shwedagon', 'bagan'].map((p, i) => (
              <span key={p}>
                <img src={`${PICS}/${p}.jpg`} alt="" />
                <b>{i + 1}</b>
              </span>
            ))}
          </div>
          <span className="mk-under">Your script becomes scenes like these</span>
        </>
      }
    />
  )
}

// ------------------------------------------------------------------------------ Shop ad

const AD_STYLES = [
  ['studio', 'Studio', 'ad_tea'],
  ['in_hand', 'In hand', 'ugc'],
  ['cinematic', 'Cinematic', 'ad_coffee'],
  ['food', 'Food', 'ad_mohinga'],
] as const
type AdStyle = (typeof AD_STYLES)[number][0]

function ShopAd({ s, onHome }: { s: Studio; onHome: () => void }) {
  const upload = useUpload()
  const make = useShopAd()
  const channel = useChannel()
  const language = channel.data?.language || 'my'
  const voices = useVoices(language)
  const [photos, setPhotos] = useState<{ id: string; url: string }[]>([])
  const asked = useContext(AskedCtx)
  const [product, setProduct] = useState(asked?.product ?? '')
  const [offer, setOffer] = useState(asked?.offer ?? '')
  const [style, setStyle] = useState<AdStyle>('studio')
  const [voice, setVoice] = useState<string | null>(null)
  const [seconds, setSeconds] = useState<15 | 30>(15)
  const choices = (voices.data ?? []).filter((v) => !v.unavailable).slice(0, 4)
  const chosen = voice ?? choices[0]?.id ?? null
  const price = useAdPrice(seconds, chosen)
  const short = shortfallOf(make.error)

  const add = async (files: FileList | null) => {
    for (const file of Array.from(files ?? []).slice(0, 4 - photos.length)) {
      const local = URL.createObjectURL(file)
      try {
        const out = await upload.mutateAsync(file)
        setPhotos((now) => [...now, { id: out.asset_id, url: local }].slice(0, 4))
      } catch {
        URL.revokeObjectURL(local)
      }
    }
  }

  const start = async () => {
    const out = await make.mutateAsync({
      photo_asset_ids: photos.map((p) => p.id),
      product: product.trim(),
      offer: offer.trim(),
      style,
      seconds,
      voice_id: chosen,
    })
    s.setProjectId(out.project_id)
    s.go('board')
  }

  const look = AD_STYLES.find((x) => x[0] === style)!
  return (
    <ToolPage
      title="Product ad"
      line="Your product photos become an ad for TikTok and Facebook."
      onHome={onHome}
      steps={
        <>
          <Step n={1} title="Your product" done={photos.length > 0} aside="up to 4 photos">
            <div className="mk-thumbs">
              {photos.map((p) => (
                <span key={p.id + p.url} className="mk-thumb">
                  <img src={p.url} alt="" />
                  <button
                    aria-label="Remove this photo"
                    onClick={() => setPhotos((now) => now.filter((x) => x !== p))}
                  >
                    ×
                  </button>
                </span>
              ))}
              {photos.length < 4 ? (
                <label className="mk-thumb-add" aria-label="Add a photo">
                  {upload.isPending ? <span className="mk-spin" /> : <IconPlus size={18} />}
                  <input
                    type="file"
                    accept="image/*"
                    multiple
                    hidden
                    onChange={(e) => void add(e.target.files)}
                  />
                </label>
              ) : null}
              {photos.length === 0 ? (
                <small className="mk-hint">A clear photo of the product, on its own</small>
              ) : null}
            </div>
            {upload.error ? <p className="mk-err">{messageOf(upload.error)}</p> : null}
          </Step>
          <Step n={2} title="What to say" done={product.trim().length > 0}>
            <div className="mk-pair">
              <input
                className="mk-input"
                value={product}
                maxLength={120}
                onChange={(e) => setProduct(e.target.value)}
                placeholder="Product, e.g. Shwe Lahpet"
                aria-label="Product"
              />
              <input
                className="mk-input"
                value={offer}
                maxLength={120}
                onChange={(e) => setOffer(e.target.value)}
                placeholder="Offer (optional)"
                aria-label="Offer"
              />
            </div>
            <small className="mk-hint">Lumina writes the words for you.</small>
          </Step>
          <Step n={3} title="Style">
            <div className="mk-looks" role="radiogroup" aria-label="Style">
              {AD_STYLES.map(([id, name, pic]) => (
                <button
                  key={id}
                  role="radio"
                  aria-checked={style === id}
                  className={style === id ? 'on' : ''}
                  onClick={() => setStyle(id)}
                >
                  <span className="mk-look-pic">
                    <img src={`${PICS}/${pic}.jpg`} alt="" />
                    {style === id ? (
                      <span className="mk-tick">
                        <IconCheck size={12} />
                      </span>
                    ) : null}
                  </span>
                  {name}
                </button>
              ))}
            </div>
          </Step>
          <Step n={4} title="Voice and length">
            <div className="mk-row">
              {choices.length ? (
                <Seg
                  label="Voice"
                  value={voice ?? choices[0]!.id}
                  onChange={setVoice}
                  options={choices.map((v) => [v.id, v.name || v.character] as const)}
                />
              ) : null}
              <Seg
                label="Length"
                value={String(seconds) as '15' | '30'}
                onChange={(v) => setSeconds(Number(v) as 15 | 30)}
                options={
                  [
                    ['15', '15 s'],
                    ['30', '30 s'],
                  ] as const
                }
              />
            </div>
          </Step>
        </>
      }
      foot={
        <Foot
          s={s}
          price={price.data ? `${price.data.price} credits` : '…'}
          note={`${price.data?.shots ?? 5} shots of your product, the words and the voice. Motion is priced later.`}
          missing={
            !photos.length
              ? 'Add a product photo to start'
              : !product.trim()
                ? 'Name the product'
                : null
          }
          short={short}
          error={make.error}
          busy={make.isPending || upload.isPending}
          label="Make my ad"
          busyLabel="Writing your ad…"
          onGo={() => void start()}
        />
      }
      example={
        <>
          <span className="mk-tag">Example</span>
          <div className="mk-phone shape-9x16">
            <img className="mv-push_in" src={`${PICS}/${look[2]}.jpg`} alt="" />
            <span className="mk-cap">
              {product.trim() || 'ရွှေလက်ဖက်'}
              <br />
              <em>{offer.trim() || '၂၀% လျှော့ ဒီတစ်ပတ်ပဲ'}</em>
            </span>
          </div>
          <span className="mk-under">
            Your product, in the style you choose · 9:16, captions on
          </span>
        </>
      }
    />
  )
}

// ------------------------------------------------------------------------ Comic to video

const COMIC_STYLES = [
  ['keep', 'Keep my art', 'manga_bw', '50% 10%'],
  ['anime', 'Anime colour', 'anime_market', ''],
  ['ghibli', 'Ghibli warm', 'anime_inle', ''],
  ['watercolour', 'Watercolour', 'watercolour', ''],
] as const
type ComicStyle = (typeof COMIC_STYLES)[number][0]

function ComicToVideo({ s, onHome }: { s: Studio; onHome: () => void }) {
  const upload = useUpload()
  const make = useComicVideo()
  const channel = useChannel()
  const voices = useVoices(channel.data?.language || 'my')
  const [pages, setPages] = useState<{ id: string; url: string }[]>([])
  //: Every page of a PDF or comic archive, to pick from — a chapter is longer than a video.
  const [book, setBook] = useState<{
    pages: { id: string; url: string }[]
    leftOut: number
  } | null>(null)
  const split = useComicPages()
  const [style, setStyle] = useState<ComicStyle>('keep')
  const [voice, setVoice] = useState<string | null>(null)
  const [aspect, setAspect] = useState<'9:16' | '16:9'>('9:16')
  const choices = (voices.data ?? []).filter((v) => !v.unavailable).slice(0, 4)
  const chosen = voice ?? choices[0]?.id ?? null
  const price = useComicPrice(pages.length, style, chosen)
  const short = shortfallOf(make.error)

  const isBook = (f: File) => /\.(pdf|cbz|zip)$/i.test(f.name) || /pdf|zip/.test(f.type)
  const add = async (files: FileList | null) => {
    const all = Array.from(files ?? [])
    for (const file of all.filter(isBook).slice(0, 1)) {
      try {
        const out = await split.mutateAsync(file)
        const got = out.page_asset_ids.map((id) => ({ id, url: assetUrl(id) }))
        setBook({ pages: got, leftOut: out.left_out ?? 0 })
        setPages((now) => [...now, ...got].slice(0, 10))
      } catch {
        /* the reason is shown under the pages */
      }
    }
    for (const file of all.filter((f) => !isBook(f)).slice(0, 10 - pages.length)) {
      const local = URL.createObjectURL(file)
      try {
        const out = await upload.mutateAsync(file)
        setPages((now) => [...now, { id: out.asset_id, url: local }].slice(0, 10))
      } catch {
        URL.revokeObjectURL(local)
      }
    }
  }

  const start = async () => {
    const out = await make.mutateAsync({
      page_asset_ids: pages.map((p) => p.id),
      style,
      aspect,
      voice_id: chosen,
    })
    s.setProjectId(out.project_id)
    s.go('board')
  }

  const look = COMIC_STYLES.find((x) => x[0] === style)!
  return (
    <ToolPage
      title="Comic to video"
      line="Manga pages, comics or drawings become narrated scenes."
      onHome={onHome}
      steps={
        <>
          <Step
            n={1}
            title="Your pages"
            done={pages.length > 0}
            aside={pages.length ? `${pages.length} of 10 · in reading order` : 'up to 10 pages'}
          >
            <div className="mk-thumbs">
              {pages.map((p, i) => (
                <span key={p.id + p.url} className="mk-thumb tall">
                  <img src={p.url} alt="" />
                  <b>{i + 1}</b>
                  <button
                    aria-label={`Remove page ${i + 1}`}
                    onClick={() => setPages((now) => now.filter((x) => x !== p))}
                  >
                    ×
                  </button>
                </span>
              ))}
              {pages.length < 10 ? (
                <label className="mk-thumb-add tall" aria-label="Add pages">
                  {upload.isPending || split.isPending ? (
                    <span className="mk-spin" />
                  ) : (
                    <IconPlus size={18} />
                  )}
                  <input
                    type="file"
                    accept="image/*,application/pdf,.pdf,.cbz,.zip"
                    multiple
                    hidden
                    onChange={(e) => void add(e.target.files)}
                  />
                </label>
              ) : null}
              {pages.length === 0 ? (
                <small className="mk-hint">
                  Pages, a PDF or a CBZ — each page becomes a scene, read aloud
                </small>
              ) : null}
            </div>
            {book && book.pages.length > pages.length ? (
              <div className="mk-book">
                <small>
                  From your file · {book.pages.length} pages
                  {book.leftOut ? ` (the first ${book.pages.length})` : ''} · tap to choose up to 10
                </small>
                <div className="mk-book-pages">
                  {book.pages.map((p, i) => {
                    const on = pages.some((x) => x.id === p.id)
                    return (
                      <button
                        key={p.id}
                        type="button"
                        className={on ? 'on' : ''}
                        aria-pressed={on}
                        aria-label={`Page ${i + 1}`}
                        disabled={!on && pages.length >= 10}
                        onClick={() =>
                          setPages((now) =>
                            on
                              ? now.filter((x) => x.id !== p.id)
                              : book.pages.filter(
                                  (x) => x.id === p.id || now.some((y) => y.id === x.id),
                                ),
                          )
                        }
                      >
                        <img src={p.url} alt="" loading="lazy" />
                        <b>{i + 1}</b>
                      </button>
                    )
                  })}
                </div>
              </div>
            ) : null}
            {upload.error || split.error ? (
              <p className="mk-err">{messageOf(upload.error ?? split.error)}</p>
            ) : null}
          </Step>
          <Step n={2} title="Style">
            <div className="mk-looks" role="radiogroup" aria-label="Style">
              {COMIC_STYLES.map(([id, name, pic, pos]) => (
                <button
                  key={id}
                  role="radio"
                  aria-checked={style === id}
                  className={style === id ? 'on' : ''}
                  onClick={() => setStyle(id)}
                >
                  <span className="mk-look-pic">
                    <img
                      src={`${PICS}/${pic}.jpg`}
                      alt=""
                      style={pos ? { objectPosition: pos } : undefined}
                    />
                    {style === id ? (
                      <span className="mk-tick">
                        <IconCheck size={12} />
                      </span>
                    ) : null}
                  </span>
                  {name}
                </button>
              ))}
            </div>
          </Step>
          <Step n={3} title="Narrator and format">
            <div className="mk-row">
              {choices.length ? (
                <Seg
                  label="Narrator"
                  value={chosen ?? choices[0]!.id}
                  onChange={setVoice}
                  options={choices.map((v) => [v.id, v.name || v.character] as const)}
                />
              ) : null}
              <Seg
                label="Format"
                value={aspect}
                onChange={setAspect}
                options={
                  [
                    ['9:16', 'TikTok 9:16'],
                    ['16:9', 'YouTube 16:9'],
                  ] as const
                }
              />
            </div>
          </Step>
        </>
      }
      foot={
        <Foot
          s={s}
          price={pages.length && price.data ? `${price.data.price} credits` : 'Priced by the page'}
          note={
            style === 'keep'
              ? 'The narration. Motion is priced on the storyboard.'
              : 'Each page redrawn, and the narration. Motion is priced later.'
          }
          missing={pages.length ? null : 'Add your pages to start'}
          short={short}
          error={make.error}
          busy={make.isPending || upload.isPending}
          label="Make my video"
          busyLabel="Reading your pages…"
          onGo={() => void start()}
        />
      }
      example={
        <>
          <span className="mk-tag">Example</span>
          <div className="mk-comic">
            <span className="mk-page">
              <img src={pages[0]?.url ?? `${PICS}/manga_bw.jpg`} alt="" />
            </span>
            <span className="mk-arrow" aria-hidden="true">
              →
            </span>
            <div className={`mk-phone shape-${aspect.replace(':', 'x')}`}>
              <img
                className="mv-push_in"
                src={style === 'keep' && pages[0] ? pages[0].url : `${PICS}/${look[2]}.jpg`}
                style={look[3] ? { objectPosition: look[3] } : undefined}
                alt=""
              />
              <span className="mk-cap">ခဏနေဦး!</span>
            </div>
          </div>
          <span className="mk-under">Your page becomes a moving, narrated scene</span>
        </>
      }
    />
  )
}

// ------------------------------------------------------------------------------ AI image

const IMAGE_STYLES = [
  ['photo', 'Photo', 'market'],
  ['anime', 'Anime', 'anime_girl'],
  ['watercolour', 'Watercolour', 'watercolour'],
  ['old_film', 'Old film', 'old_family'],
] as const
type ImageStyle = (typeof IMAGE_STYLES)[number][0]

function AiImage({
  s,
  onHome,
  onMove,
}: {
  s: Studio
  onHome: () => void
  onMove: (picked: Picked) => void
}) {
  const make = useAiImage()
  const askedPrompt = useContext(AskedCtx)?.prompt ?? ''
  const [prompt, setPrompt] = useState(askedPrompt)
  const [style, setStyle] = useState<ImageStyle>('photo')
  const [aspect, setAspect] = useState<Shape>('9:16')
  const [count, setCount] = useState<1 | 2 | 4>(2)
  const [made, setMade] = useState<string | null>(null)
  const price = useImagePrice(count, aspect)
  const short = shortfallOf(make.error)

  const start = async () => {
    const out = await make.mutateAsync({ prompt: prompt.trim(), style, aspect, count })
    setMade(out.project_id)
  }

  if (made) {
    return (
      <Pictures
        projectId={made}
        aspect={aspect}
        prompt={prompt}
        onAgain={() => {
          setMade(null)
          void start()
        }}
        onEdit={() => setMade(null)}
        onMove={onMove}
        onHome={onHome}
      />
    )
  }

  const look = IMAGE_STYLES.find((x) => x[0] === style)!
  return (
    <ToolPage
      title="AI image"
      line="Describe a picture. Lumina draws it."
      onHome={onHome}
      steps={
        <>
          <Step n={1} title="Describe it" done={prompt.trim().length > 0}>
            <textarea
              className="mk-input mk-text"
              rows={4}
              value={prompt}
              maxLength={600}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="e.g. a tea shop in Yangon at dawn, steam rising from the cups"
              aria-label="Describe the picture"
            />
          </Step>
          <Step n={2} title="Style">
            <div className="mk-looks" role="radiogroup" aria-label="Style">
              {IMAGE_STYLES.map(([id, name, pic]) => (
                <button
                  key={id}
                  role="radio"
                  aria-checked={style === id}
                  className={style === id ? 'on' : ''}
                  onClick={() => setStyle(id)}
                >
                  <span className="mk-look-pic">
                    <img src={`${PICS}/${pic}.jpg`} alt="" />
                    {style === id ? (
                      <span className="mk-tick">
                        <IconCheck size={12} />
                      </span>
                    ) : null}
                  </span>
                  {name}
                </button>
              ))}
            </div>
          </Step>
          <Step n={3} title="Shape and how many">
            <div className="mk-row">
              <Seg
                label="Shape"
                value={aspect}
                onChange={setAspect}
                options={
                  [
                    ['9:16', '9:16'],
                    ['1:1', '1:1'],
                    ['16:9', '16:9'],
                  ] as const
                }
              />
              <Seg
                label="How many"
                value={String(count) as '1' | '2' | '4'}
                onChange={(v) => setCount(Number(v) as 1 | 2 | 4)}
                options={
                  [
                    ['1', '1'],
                    ['2', '2'],
                    ['4', '4'],
                  ] as const
                }
              />
            </div>
          </Step>
        </>
      }
      foot={
        <Foot
          s={s}
          price={price.data ? `${price.data.price} credits` : '…'}
          note={`${count === 1 ? 'One picture' : `${count} pictures to choose from`} · a failed one is refunded`}
          missing={prompt.trim() ? null : 'Describe the picture to start'}
          short={short}
          error={make.error}
          busy={make.isPending}
          label="Make images"
          busyLabel="Starting…"
          onGo={() => void start()}
        />
      }
      example={
        <>
          <span className="mk-tag">Example</span>
          <div className={`mk-phone shape-${aspect.replace(':', 'x')}`}>
            <img src={`${PICS}/${look[2]}.jpg`} alt="" />
          </div>
          <span className="mk-under">A picture like this, in the shape you choose</span>
        </>
      }
    />
  )
}

function Pictures({
  projectId,
  aspect,
  prompt,
  title = 'AI image',
  onAgain,
  onEdit,
  onMove,
  onHome,
}: {
  projectId: string
  aspect: Shape
  prompt: string
  title?: string
  onAgain: () => void
  onEdit: () => void
  onMove: (picked: Picked) => void
  onHome: () => void
}) {
  const pictures = usePictures(projectId)
  const scenes = pictures.data ?? []
  const drawn = scenes.filter((x) => x.preview_asset_id).length
  const waiting =
    scenes.length === 0 || scenes.some((x) => !x.preview_asset_id && x.state !== 'failed')
  return (
    <View>
      <div className="mk-pics">
        <header className="mk-pics-head">
          <nav className="mk-crumb" aria-label="Breadcrumb">
            <button onClick={onHome}>Generate</button>
            <span>/</span>
            <button onClick={onEdit}>{title}</button>
          </nav>
          <h1 className="mk-title">{waiting ? 'Drawing your pictures…' : 'Your pictures'}</h1>
          <p className="mk-line">{prompt}</p>
        </header>
        <div className={`mk-grid n${scenes.length || 2}`}>
          {(scenes.length ? scenes : [null, null]).map((x, i) => (
            <figure key={x?.id ?? i} className={`mk-pic shape-${aspect.replace(':', 'x')}`}>
              {x?.preview_asset_id ? (
                <>
                  <img src={assetUrl(x.preview_asset_id)} alt={`Picture ${i + 1}`} />
                  <figcaption>
                    <a
                      className="btn sm mk-icon"
                      href={downloadUrl(x.preview_asset_id, `lumina-picture-${i + 1}`)}
                      aria-label={`Download picture ${i + 1}`}
                      title="Download"
                    >
                      <IconDownload size={15} />
                    </a>
                    <button
                      className="btn sm primary"
                      onClick={() =>
                        onMove({
                          id: x.preview_asset_id!,
                          url: assetUrl(x.preview_asset_id!),
                          name: `Picture ${i + 1}`,
                        })
                      }
                    >
                      Make it move
                    </button>
                  </figcaption>
                </>
              ) : x?.state === 'failed' ? (
                <span className="mk-wait">
                  <b>That one did not work</b>
                  {/* Why, when the server said — "No face was found in the photo" is fixable. */}
                  <small>{x.error ? `${x.error} ` : ''}Its credits are back.</small>
                </span>
              ) : (
                <span className="mk-wait" role="status">
                  <span className="mk-spin" aria-hidden="true" />
                </span>
              )}
            </figure>
          ))}
        </div>
        <div className="mk-pics-foot">
          <span className="mk-hint">
            {waiting ? `${drawn} of ${scenes.length || '…'} drawn` : 'Kept in Your videos'}
          </span>
          <button className="btn" onClick={onEdit}>
            Change the words
          </button>
          <button className="btn" onClick={onAgain} disabled={waiting}>
            <IconRefresh size={14} /> Make more
          </button>
        </div>
      </div>
    </View>
  )
}

// ------------------------------------------------------------------------- Talking avatar

const PRESENTERS = [
  ['mya', 'Mya', 'presenter', '50% 18%'],
  ['susu', 'Su Su', 'ugc', '50% 22%'],
  ['kozaw', 'Ko Zaw', 'man', '50% 22%'],
] as const

function TalkingAvatar({ s, onHome }: { s: Studio; onHome: () => void }) {
  const upload = useUpload()
  const make = useTalkingAvatar()
  const channel = useChannel()
  const [who, setWho] = useState<string>('mya')
  const [own, setOwn] = useState<Picked | null>(null)
  const [consent, setConsent] = useState(false)
  const asked = useContext(AskedCtx)
  const [words, setWords] = useState(asked?.words ?? '')
  const [voice, setVoice] = useState<string | null>(null)
  const [aspect, setAspect] = useState<'9:16' | '16:9'>('9:16')
  const [made, setMade] = useState<{ projectId: string; sceneId: string } | null>(null)
  const voices = useVoices(/[\u1000-\u109f]/.test(words) ? 'my' : channel.data?.language || 'my')
  const choices = (voices.data ?? []).filter((v) => !v.unavailable).slice(0, 4)
  const chosen = voice ?? choices[0]?.id ?? null
  const quote = useTalkingQuote(words, chosen)
  const short = shortfallOf(make.error)
  const presenter = PRESENTERS.find((p) => p[0] === who)
  const face = who === 'you' ? own?.url : presenter ? `${PICS}/${presenter[2]}.jpg` : undefined
  const ready =
    !!words.trim() &&
    !!quote.data &&
    !quote.isError &&
    !!chosen &&
    (who !== 'you' || (!!own && consent))

  const pickOwn = async (file: File | undefined) => {
    if (!file) return
    const local = URL.createObjectURL(file)
    try {
      const out = await upload.mutateAsync(file)
      setOwn({ id: out.asset_id, url: local, name: file.name })
      setWho('you')
    } catch {
      URL.revokeObjectURL(local)
    }
  }

  const start = async () => {
    let portrait = own?.id
    if (who !== 'you' && presenter) {
      // Lumina's own presenters are pictures in the Studio; sent up like any photo, and
      // stored once however many times they are used.
      const blob = await (await fetch(`${PICS}/${presenter[2]}.jpg`)).blob()
      portrait = (
        await upload.mutateAsync(new File([blob], `${presenter[0]}.jpg`, { type: 'image/jpeg' }))
      ).asset_id
    }
    if (!portrait || !chosen) return
    const out = await make.mutateAsync({
      portrait_asset_id: portrait,
      words: words.trim(),
      voice_id: chosen,
      aspect,
      consent: who !== 'you' || consent,
    })
    setMade({ projectId: out.project_id, sceneId: out.scene_id! })
  }

  if (made && face) {
    return (
      <Made
        s={s}
        projectId={made.projectId}
        sceneId={made.sceneId}
        still={face}
        aspect={aspect}
        what={`Talking avatar · ${quote.data?.seconds ?? ''} s`}
        tool="Talking presenter"
        sound
        onAgain={() => setMade(null)}
        onHome={onHome}
      />
    )
  }

  return (
    <ToolPage
      title="Talking presenter"
      line="A presenter, or you, reads your words. Lips in sync."
      onHome={onHome}
      steps={
        <>
          <Step n={1} title="Who speaks" done={who !== 'you' || (!!own && consent)}>
            <div className="mk-faces" role="radiogroup" aria-label="Who speaks">
              {PRESENTERS.map(([id, name, pic, pos]) => (
                <button
                  key={id}
                  role="radio"
                  aria-checked={who === id}
                  className={who === id ? 'on' : ''}
                  onClick={() => setWho(id)}
                >
                  <span className="mk-face">
                    <img src={`${PICS}/${pic}.jpg`} alt="" style={{ objectPosition: pos }} />
                  </span>
                  {name}
                </button>
              ))}
              <label className={`mk-face-you${who === 'you' ? ' on' : ''}`}>
                <span className="mk-face">
                  {own ? (
                    <img src={own.url} alt="" />
                  ) : upload.isPending ? (
                    <span className="mk-spin" />
                  ) : (
                    <IconPlus size={18} />
                  )}
                </span>
                You
                <input
                  type="file"
                  accept="image/*"
                  hidden
                  onChange={(e) => void pickOwn(e.target.files?.[0])}
                  onClick={() => own && setWho('you')}
                />
              </label>
            </div>
            {who === 'you' ? (
              <label className="mk-consent">
                <input
                  type="checkbox"
                  checked={consent}
                  onChange={(e) => setConsent(e.target.checked)}
                />
                <span>This is me, or I have permission from the person in this photo.</span>
              </label>
            ) : null}
            {upload.error ? <p className="mk-err">{messageOf(upload.error)}</p> : null}
          </Step>
          <Step
            n={2}
            title="What they say"
            done={!!words.trim() && !!quote.data}
            aside={quote.data && words.trim() ? `about ${quote.data.seconds} s` : 'up to 30 s'}
          >
            <textarea
              className="mk-input mk-text"
              rows={3}
              value={words}
              maxLength={600}
              onChange={(e) => setWords(e.target.value)}
              placeholder="မင်္ဂလာပါ။ ဒီအပတ်မှာ ဆိုင်ကို ပစ္စည်းအသစ်တွေ ရောက်လာပါပြီ။"
              aria-label="What they say"
            />
            {quote.isError && words.trim() ? (
              <p className="mk-err">{messageOf(quote.error)}</p>
            ) : null}
          </Step>
          <Step n={3} title="Voice and format">
            <div className="mk-row">
              {choices.length ? (
                <Seg
                  label="Voice"
                  value={chosen ?? choices[0]!.id}
                  onChange={setVoice}
                  options={choices.map((v) => [v.id, v.name || v.character] as const)}
                />
              ) : null}
              <Seg
                label="Format"
                value={aspect}
                onChange={setAspect}
                options={
                  [
                    ['9:16', '9:16'],
                    ['16:9', '16:9'],
                  ] as const
                }
              />
            </div>
          </Step>
        </>
      }
      foot={
        <Foot
          s={s}
          price={
            quote.data && words.trim() ? `${quote.data.price} credits` : 'Priced by the second'
          }
          note="The voice and the lip-sync · a failed one is refunded"
          missing={
            who === 'you' && !own
              ? 'Add your photo'
              : who === 'you' && !consent
                ? 'Tick the permission box'
                : !words.trim()
                  ? 'Write what they say'
                  : ready
                    ? null
                    : 'Pricing your words…'
          }
          short={short}
          error={make.error}
          busy={make.isPending || upload.isPending}
          label="Generate"
          busyLabel="Starting…"
          onGo={() => void start()}
        />
      }
      example={
        <>
          <span className="mk-tag">Example</span>
          <div className={`mk-phone shape-${aspect.replace(':', 'x')}`}>
            {face ? (
              <img
                src={face}
                alt=""
                style={presenter && who !== 'you' ? { objectPosition: presenter[3] } : undefined}
              />
            ) : null}
            <span className="mk-cap">{words.trim().slice(0, 60) || 'မင်္ဂလာပါ။ ဒီအပတ်မှာ…'}</span>
          </div>
          <span className="mk-under">Lips move with the words</span>
        </>
      }
    />
  )
}
