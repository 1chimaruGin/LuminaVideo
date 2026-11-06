/**
 * The flow.
 *
 * Three fixed regions: context on top, the work in the middle, the one action at the bottom
 * in the thumb zone. Navigation is progress through the funnel — Start, Recipe, Storyboard,
 * Deliver — shown as four segments rather than a menu. Anything outside the funnel opens as
 * a sheet, so it stays a detour instead of becoming a rail.
 */
import {
  createContext,
  lazy,
  Suspense,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { createPortal } from 'react-dom'

import { afterBrief, GENERATE_PAUSED, homeFor, stepsFor, type Screen } from './data'
import { useLiveStudio, type Studio } from './live'
import { Beta } from './Beta'
import markUrl from '../assets/lumina-disc-320.webp'
import { Menu } from './screens/Menu'
import { Home } from './screens/Home'
import { Start } from './screens/Start'
import { Projects } from './screens/Projects'
import { Auth } from './screens/Auth'
import { Welcome } from './screens/Welcome'

/*
 * The rest of the screens load when they are first opened.
 *
 * Bundled together, the app was one 545 KB script: opening Home downloaded and parsed the
 * 9,700-line editor, Generate and every other screen first. Home, the project list, the start
 * of a new video and sign-in stay in the first download — they are where every visit begins.
 * The editor and the brief are fetched as soon as the browser is idle (`Screen`), so opening a
 * video does not wait on the network.
 */
const Brief = lazy(() => import('./screens/Brief').then((m) => ({ default: m.Brief })))
const Board = lazy(() => import('./screens/Board').then((m) => ({ default: m.Board })))
const Deliver = lazy(() => import('./screens/Deliver').then((m) => ({ default: m.Deliver })))
const Identity = lazy(() => import('./screens/Identity').then((m) => ({ default: m.Identity })))
const Credits = lazy(() => import('./screens/Credits').then((m) => ({ default: m.Credits })))
const Voice = lazy(() => import('./screens/Voice').then((m) => ({ default: m.Voice })))
const Generate = lazy(() => import('./screens/Generate').then((m) => ({ default: m.Generate })))
const Split = lazy(() => import('./screens/Split').then((m) => ({ default: m.Split })))
const Profile = lazy(() => import('./screens/Profile').then((m) => ({ default: m.Profile })))
const Script = lazy(() => import('./screens/Script').then((m) => ({ default: m.Script })))
const Story = lazy(() => import('./screens/Story').then((m) => ({ default: m.Story })))
const SceneDetail = lazy(() => import('./screens/Scene').then((m) => ({ default: m.SceneDetail })))
const Clips = lazy(() => import('./screens/Clips').then((m) => ({ default: m.Clips })))
const Captions = lazy(() => import('./screens/Captions').then((m) => ({ default: m.Captions })))
const VoiceLibrary = lazy(() =>
  import('./screens/VoiceLibrary').then((m) => ({ default: m.VoiceLibrary })),
)
import { preparingOf, useChannel, useProject, useProjects, useSession } from '../api/queries'
import { Toasts } from './toasts'
import { ConnectionBanner, ErrorBoundary, LoadError } from './Trouble'
import { IconBack, IconChevron, IconCoin, IconGrid, IconHome, IconPencil, IconPlus } from './icons'
import { usePopover } from './popover'
import './app.css'
import './redesign.css'
//: After app.css, so the editor's layout wins where both style the same pieces.
import './editor.css'
import './screens.css'
import './styles/start.css'
import './styles/account.css'
import './styles/money.css'
import './styles/deliver.css'
import './styles/generate.css'
import './styles/brief.css'
import './styles/voice.css'
import './styles/make.css'
import './styles/magic.css'
import './styles/library.css'
import './styles/preview.css'
import './styles/story.css'
import './styles/split.css'

export function App() {
  const s = useLiveStudio()
  const [menu, setMenu] = useState(false)
  const [slot, setSlot] = useState<HTMLElement | null>(null)
  const [actionSlot, setActionSlot] = useState<HTMLElement | null>(null)

  // Per lane, because the lanes do not walk the same screens.
  const inFunnel = stepsFor(s.recipe).includes(s.screen)
  //: Inside a video: one of its steps, or a page under one (a scene, the preview), once the
  //: video exists. Picking a task (Start, and the brief before anything is uploaded) is not.
  const inProject =
    Boolean(s.projectId) &&
    s.screen !== 'start' &&
    (inFunnel || s.screen === 'scene' || s.screen === 'preview')
  const topPage = TOP_PAGES.has(s.screen)
  const session = useSession().data
  const initial = (session?.display_name?.trim() || session?.email || s.channel?.name || '?')
    .charAt(0)
    .toUpperCase()

  // The tab says which screen it is, so several open Studio tabs can be told apart.
  const tabTitle =
    s.signedIn && s.screen !== 'auth' && s.screen !== 'home'
      ? `${TITLES[s.screen]} · Lumina Creator Studio`
      : 'Lumina Creator Studio'
  useEffect(() => {
    document.title = tabTitle
  }, [tabTitle])

  //: The first moment the Studio is on screen — its entrance plays then, and never again on
  //: a screen change, which the view transition animates instead.
  const [arrived, setArrived] = useState(false)
  useEffect(() => {
    if (!s.signedIn) return
    const t = window.setTimeout(() => setArrived(true), 700)
    return () => window.clearTimeout(t)
  }, [s.signedIn])

  //: A saved session is being checked: the same night and mark the page opened on (see
  //: `index.html`), held until there is an answer, rather than the sign-in screen.
  if (s.checking) {
    return (
      <div className="shell">
        <div className="boot" aria-busy="true" aria-label="Opening Lumina">
          <img src="/icon-192.png" alt="" />
        </div>
      </div>
    )
  }

  //: A saved session the server could not be asked about. Said as that, with a way to ask
  //: again — the sign-in form here would claim the session had gone when it may be fine.
  if (s.unreachable) {
    return (
      <div className="shell">
        <ConnectionBanner />
        <View center mid>
          <LoadError
            error={s.sessionError}
            onRetry={s.retrySession}
            what="Could not reach Lumina. Check your connection and try again."
          />
        </View>
      </div>
    )
  }

  if (!s.signedIn) {
    return (
      <div className="shell">
        <div />
        <ConnectionBanner />
        <Auth onDone={s.signIn} />
      </div>
    )
  }

  return (
    <div className={`shell${arrived ? '' : ' arriving'}`}>
      {/*
       * The header, in the design's three kinds:
       *  - a top page (Home, Your videos, Credits, Account): the mark, then credits, New
       *    video and your avatar, which opens the menu;
       *  - a page of its own (New video, Identity kit…): back, the mark, and the page's name;
       *  - inside a video: back, the video's name over what it is, and its steps in the
       *    middle. The editor fills the middle with its own tools instead (`useTopbarSlot`).
       */}
      <header className={`topbar${inProject ? ' in-video' : ''}${topPage ? ' top-page' : ''}`}>
        {topPage ? null : (
          <button
            className="iconbtn back"
            onClick={() => {
              const leave = () => {
                if (s.canGoBack) s.back()
                else s.go('home')
              }
              //: Inside Generate, one step up its own path first: tool, category, home. Imported
              //: here, not at the top, so Generate's code loads with its screen; on that screen
              //: it is already loaded and this resolves at once.
              if (s.screen === 'generate') {
                void import('./screens/Generate').then((m) => {
                  if (!m.generateUp()) leave()
                })
                return
              }
              leave()
            }}
            aria-label="Back"
          >
            <IconBack size={18} />
          </button>
        )}
        {/*
         * Home from anywhere: inside a video the mark stands alone, before the video's name —
         * the avatar's menu gives way to the screen's own action there, and the back arrow
         * walks back through history, so without this there was no way straight home.
         */}
        {inProject ? (
          <button className="home-mark" onClick={() => s.go('home')} aria-label="Home" title="Home">
            <img src={markUrl} alt="" />
          </button>
        ) : null}
        {inProject && s.screen === 'scene' ? (
          //: A scene is a page under the storyboard: it names itself, and the video above it.
          <div className="who">
            <b>{sceneTitle(s)}</b>
            <small className="who-meta">{s.project} · Storyboard</small>
          </div>
        ) : inProject ? (
          <div className="who">
            <ProjectName key={s.projectId} name={s.project} onRename={s.renameProject} />
            <small className="who-meta">{videoMeta(s)}</small>
            {/* A phone has no room for the steps: the line under the name counts them, and
                opens them, so Edit is a tap away from Export as it is on a wide screen. */}
            {s.screen !== 'scene' ? <PhoneSteps s={s} /> : null}
          </div>
        ) : (
          <>
            {/* The badge beside the mark, not inside its button: a button cannot hold another. */}
            <span className="brand-wrap">
              <button
                className="brand"
                onClick={() => s.go('home')}
                aria-label="Lumina Creator Studio — home"
              >
                <img src={markUrl} alt="" />
                {/* Lumina is the company; this app is its Creator Studio. */}
                <span className="brand-word">
                  <b>Lumina</b>
                  <small>Creator Studio</small>
                </span>
              </button>
              <Beta />
            </span>
            {topPage ? null : <span className="page-name">{TITLES[s.screen]}</span>}
          </>
        )}

        <div className="topbar-mid">
          {/*
           * The video's steps, on every screen of it — the editor too — centred on the bar
           * itself, so they stay in one place from page to page whatever sits either side.
           */}
          {inProject && s.screen !== 'scene' ? <Steps s={s} /> : null}
          <div className="topbar-slot" ref={setSlot} />
        </div>

        <button className="credits" onClick={() => s.go('credits')} title="Credits">
          <i aria-hidden="true" />
          {/* A dash, not 0, when the balance has never arrived: 0 says the credits are gone. */}
          {s.balanceKnown ? <Balance value={s.balance} /> : <span className="balance">—</span>}
        </button>
        {/* The screen's one primary action, where the design puts it (see `HeaderAction`). */}
        <div className="topbar-action" ref={setActionSlot} />
        {topPage ? (
          <button className="btn primary sm new-video" onClick={() => s.go('start')}>
            <IconPlus size={15} />
            New video
          </button>
        ) : null}
        <button className="avatar" onClick={() => setMenu(true)} aria-label="Account and menu">
          {initial}
        </button>
      </header>

      <ConnectionBanner />

      {/* The open project could not be loaded: said over every step of it, so the editor's
          empty "Untitled" is not mistaken for a project with nothing in it. */}
      {s.error && inFunnel ? (
        <LoadError error={s.error} onRetry={s.retryLoad} what="This video could not be loaded." />
      ) : null}

      {/* Said once, at the top of every screen of the project, rather than as an error from
          whichever button is pressed first. */}
      {s.footageGone && s.projectId && inFunnel ? (
        <p className="gone-note" role="status">
          <b>The original video was removed after a long time without use.</b> Your finished videos
          are still here to download. To edit or export this one again, start a new video from the
          same file.
        </p>
      ) : null}

      {/* Around the screen and not the header, so a screen that throws leaves the way
          out — the mark, the nav, the menu — still on screen. */}
      <TopbarSlot.Provider value={slot}>
        <ActionSlot.Provider value={actionSlot}>
          <ErrorBoundary resetKey={s.screen}>
            {/* Nothing while a screen's code arrives — a moment, and usually already here. */}
            <Suspense fallback={null}>
              <Screen s={s} />
            </Suspense>
          </ErrorBoundary>
        </ActionSlot.Provider>
      </TopbarSlot.Provider>

      {/*
       * On a phone the way around moves to the thumb: five tabs at the bottom, the new-video
       * button raised in the middle. Not inside a video — the editor and its steps need the
       * whole height, and their own bar says where you are.
       */}
      {inProject || inFunnel ? null : (
        <nav className="tabbar" aria-label="Studio">
          <button
            onClick={() => s.go('home')}
            aria-current={s.screen === 'home' ? 'page' : undefined}
          >
            <IconHome size={20} />
            <span>Home</span>
          </button>
          <button
            onClick={() => s.go('projects')}
            aria-current={s.screen === 'projects' ? 'page' : undefined}
          >
            <IconGrid size={20} />
            <span>Videos</span>
          </button>
          <button className="tabbar-new" onClick={() => s.go('start')} aria-label="New video">
            <IconPlus size={22} />
          </button>
          <button
            onClick={() => s.go('credits')}
            aria-current={s.screen === 'credits' ? 'page' : undefined}
          >
            <IconCoin size={20} />
            <span>Credits</span>
          </button>
          <button
            onClick={() => s.go('profile')}
            aria-current={s.screen === 'profile' ? 'page' : undefined}
          >
            <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true">
              <circle cx="10" cy="7" r="3.5" stroke="currentColor" strokeWidth="1.5" />
              <path
                d="M3.5 17a6.5 6.5 0 0113 0"
                stroke="currentColor"
                strokeWidth="1.5"
                strokeLinecap="round"
              />
            </svg>
            <span>You</span>
          </button>
        </nav>
      )}

      <Toasts onCredits={() => s.go('credits')} />

      {menu ? <Menu s={s} onClose={() => setMenu(false)} /> : null}
    </div>
  )
}

const TITLES: Record<Screen, string> = {
  home: 'Studio',
  preview: 'Preview',
  auth: 'Creator Studio',
  profile: 'Account',
  script: 'Script',
  scene: 'Scene',
  clips: 'Moments',
  captions: 'Editor',
  start: 'New video',
  recipe: 'New video',
  board: 'Edit',
  deliver: 'Export',
  projects: 'Your videos',
  identity: 'Identity kit',
  credits: 'Credits',
  voice: 'Your voice',
  voices: 'Voices',
  generate: 'Generate',
  split: 'Split into episodes',
}

/** The pages you move between, rather than into: no back button, and New video is offered.
 *  The identity kit is one: the boards draw it with Home's header, not a page's. */
const TOP_PAGES: ReadonlySet<Screen> = new Set([
  'home',
  'projects',
  'credits',
  'profile',
  'identity',
])

/**
 * Each task's steps, as the creator thinks of them — not the server's stages, which are the
 * processing screen's business. Two steps can share a screen: Dub's voice and its edit are both
 * the editor, opened on a different tab.
 */
const LANE_STEPS: Record<string, readonly (readonly [string, Screen])[]> = {
  subtitle_only: [
    ['Words', 'recipe'],
    ['Edit', 'captions'],
    ['Export', 'deliver'],
  ],
  dub: [
    ['Words', 'recipe'],
    ['Voice', 'captions'],
    ['Edit', 'captions'],
    ['Export', 'deliver'],
  ],
  clip_long_video: [
    ['Moments', 'clips'],
    ['Edit', 'captions'],
    ['Export', 'deliver'],
  ],
  narrate: [
    ['Script', 'recipe'],
    ['Pictures & voice', 'captions'],
    ['Export', 'deliver'],
  ],
  //: As a dub's, with the recap where the words were: it is the dub's words, written.
  recap: [
    ['Recap', 'recipe'],
    ['Voice', 'captions'],
    ['Edit', 'captions'],
    ['Export', 'deliver'],
  ],
}
const GENERATE_STEPS = [
  ['Story', 'script'],
  ['Edit', 'board'],
  ['Post', 'deliver'],
] as const
const LANE_NAMES: Record<string, string> = {
  subtitle_only: 'Subtitle',
  dub: 'Dub',
  clip_long_video: 'Clip',
  narrate: 'Narrate',
  recap: 'Recap',
}

/** A video's steps, and which one is on screen. A scene belongs to the storyboard step. */
function stepsHere(s: Studio) {
  const steps = LANE_STEPS[s.recipe] ?? GENERATE_STEPS
  //: A story not yet made shows its lines on the board's screen (`Board`): still the Story step.
  const here =
    s.screen === 'board' && s.awaitDraw
      ? 'script'
      : s.screen === 'scene' || s.screen === 'preview'
        ? 'board'
        : s.screen
  return { steps, now: steps.findIndex(([, screen]) => screen === here) }
}

/** "Scene 4 of 8", for the header over one scene. */
function sceneTitle(s: Studio): string {
  const n = s.scenes.findIndex((x) => x.id === s.openScene) + 1
  return n > 0 ? `Scene ${n} of ${s.scenes.length}` : 'Scene'
}

/** "Step 1 of 4 · Words", for the phone's header. */
function stepLine(s: Studio): string {
  const { steps, now } = stepsHere(s)
  //: The editor is two steps at once on some lanes; the phone board gives its length instead.
  if (s.screen === 'captions') return videoMeta(s)
  return now < 0 ? videoMeta(s) : `Step ${now + 1} of ${steps.length} · ${steps[now]![0]}`
}

/** How far each project has got through its steps, kept in this browser. */
const REACHED_KEY = 'lumina.reached'

function reachedOf(project: string | null): number {
  if (!project) return -1
  try {
    const all = JSON.parse(localStorage.getItem(REACHED_KEY) ?? '{}') as Record<string, number>
    return typeof all[project] === 'number' ? all[project]! : -1
  } catch {
    return -1
  }
}

function rememberReached(project: string, step: number) {
  try {
    const all = JSON.parse(localStorage.getItem(REACHED_KEY) ?? '{}') as Record<string, number>
    localStorage.setItem(REACHED_KEY, JSON.stringify({ ...all, [project]: step }))
  } catch {
    // Not remembered: the steps fall back to only those up to this one.
  }
}

/**
 * The steps in the middle of a video's header — on every screen of a video, the editor too,
 * so Words, Voice and Export are one press away from anywhere in it. Any step the project has
 * reached can be gone back to *and forward to again*: going back to fix a word must not lock
 * the editor it came from. A step not reached yet stays shut; it has nothing in it yet.
 */
export function Steps({ s }: { s: Studio }) {
  const { steps, now: first } = stepsHere(s)
  //: The furthest step this screen stands for — the editor is both Voice and Edit on a dub.
  const here = s.screen === 'scene' ? 'board' : s.screen
  const furthestHere = steps.reduce((at, [, screen], i) => (screen === here ? i : at), -1)
  //: Which of the two the editor is: Voice until there is a voice, then Edit.
  const now = s.progress.voice === 'done' ? furthestHere : first
  const [stored, setStored] = useState(() => reachedOf(s.projectId))
  useEffect(() => setStored(reachedOf(s.projectId)), [s.projectId])
  useEffect(() => {
    if (s.projectId && furthestHere > stored) {
      rememberReached(s.projectId, furthestHere)
      setStored(furthestHere)
    }
  }, [s.projectId, furthestHere, stored])
  //: The furthest step whose work exists: a voice ticks Voice, an export ticks Edit and Export.
  const voiceAt = steps.findIndex(([label]) => /voice/i.test(label))
  const finished =
    s.exported?.state === 'done' ? steps.length - 1 : s.progress.voice === 'done' ? voiceAt : -1
  const reached = Math.max(now, furthestHere, stored, finished)
  return (
    <nav className="lane-steps" aria-label="Steps">
      {steps.map(([label, screen], i) => {
        const done = i < now || i <= finished
        return (
          <span key={label} className="lane-step-wrap">
            {i > 0 ? <i aria-hidden="true" /> : null}
            <button
              type="button"
              className={i === now ? 'now' : done ? 'done' : undefined}
              aria-current={i === now ? 'step' : undefined}
              //: Only to a step already reached: a later one has nothing in it yet.
              disabled={i > reached}
              onClick={() => s.go(screen)}
            >
              <b>{done ? '✓' : i + 1}</b>
              {label}
            </button>
          </span>
        )
      })}
    </nav>
  )
}

/** On a phone, the step line under the video's name, opening the steps as a list. */
function PhoneSteps({ s }: { s: Studio }) {
  const { open, setOpen, root } = usePopover()
  //: Closed once a step is chosen and its screen is up.
  useEffect(() => setOpen(false), [s.screen, setOpen])
  return (
    <span className="who-step" ref={root}>
      <button type="button" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        {stepLine(s)}
        <IconChevron size={12} />
      </button>
      {open ? (
        <span className="who-steps">
          <Steps s={s} />
        </span>
      ) : null}
    </span>
  )
}

/** What the video is, under its name: "Dub · English → Burmese · 0:48". */
function videoMeta(s: Studio): string {
  const name = (code: string | null | undefined) => {
    if (!code) return ''
    try {
      return new Intl.DisplayNames(['en'], { type: 'language' }).of(code) ?? code
    } catch {
      return code
    }
  }
  const target = name(s.planLanguage)
  const source = name(s.sourceLanguage)
  const languages = source && source !== target ? `${source} → ${target}` : target
  const secs = Math.round(s.durationMs / 1000)
  const length = secs > 0 ? `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, '0')}` : ''
  return [LANE_NAMES[s.recipe] ?? 'Generate', languages, length].filter(Boolean).join(' · ')
}

/**
 * Room in the app's header for the screen below it.
 *
 * The editor puts its pipeline and its Export button here rather than in a header row of its
 * own: two stacked headers and a bottom action bar left a 9:16 preview 305 px tall on a
 * 1440×900 window. Null until the header has mounted, and on screens that do not use it.
 */
const TopbarSlot = createContext<HTMLElement | null>(null)
export const useTopbarSlot = () => useContext(TopbarSlot)

/**
 * A screen's primary action, drawn at the header's right after the credits — where every
 * board puts it ("Looks right · Next", "Export", "Preview") — instead of a bar across the
 * bottom. On a phone it stays in the header too, as the boards show.
 */
const ActionSlot = createContext<HTMLElement | null>(null)
export function HeaderAction({ children }: { children: ReactNode }) {
  const slot = useContext(ActionSlot)
  return slot ? createPortal(children, slot) : null
}

/**
 * The video's name, renamed where it is shown: click it, type, Enter. Escape puts it back,
 * and leaving the box keeps what was typed — the way a file is renamed in a folder.
 */
function ProjectName({ name, onRename }: { name: string; onRename: (title: string) => void }) {
  const [draft, setDraft] = useState<string | null>(null)
  //: Set once the box has answered, so the blur that follows Escape or Enter does not
  //: answer a second time — after Escape, with the text that was just thrown away.
  const settled = useRef(false)
  if (draft === null) {
    return (
      <b>
        <button
          className="who-name"
          onClick={() => {
            settled.current = false
            setDraft(name)
          }}
          title="Rename"
        >
          {name}
          {/* Says the name can be changed: it read as a plain title before. */}
          <IconPencil size={12} className="who-pencil" />
        </button>
      </b>
    )
  }
  const done = (keep: boolean) => {
    if (settled.current) return
    settled.current = true
    if (keep && draft.trim() && draft.trim() !== name) onRename(draft)
    setDraft(null)
  }
  return (
    <b>
      <input
        className="who-name"
        aria-label="Video name"
        value={draft}
        maxLength={80}
        autoFocus
        onFocus={(e) => e.currentTarget.select()}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={() => done(true)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') done(true)
          if (e.key === 'Escape') done(false)
        }}
      />
    </b>
  )
}

/**
 * Open a project from a list of them.
 *
 * An exported video opens on its files; one in progress on its own lane's working screen, not
 * the storyboard — see `homeFor`. Shared by the Studio home and Your videos so the two lists
 * cannot disagree about where the same card leads.
 */
export function openProject(s: Studio, id: string, recipe: string, exported: boolean) {
  s.setProjectId(id)
  s.go(exported ? 'deliver' : homeFor(recipe))
}

function Screen({ s }: { s: Studio }) {
  //: The editor and the brief, fetched once the first screen is up and the browser is idle:
  //: kept out of the first download, but here before anyone opens a video.
  useEffect(() => {
    const fetchSoon = () => {
      void import('./screens/Captions')
      void import('./screens/Brief')
    }
    //: Not in older Safari, whatever the DOM types say.
    if (typeof window.requestIdleCallback === 'function') {
      const id = window.requestIdleCallback(fetchSoon, { timeout: 4000 })
      return () => window.cancelIdleCallback(id)
    }
    const id = window.setTimeout(fetchSoon, 1500)
    return () => window.clearTimeout(id)
  }, [])
  /*
   * A new account is welcomed once, before its first home screen: no videos yet, and the
   * channel not marked as welcomed. Skipping counts — the mark is set either way — so this is
   * never shown twice, and an account that already has videos never sees it at all.
   */
  const channel = useChannel()
  const projects = useProjects()
  const preparing = preparingOf(useProject(s.projectId).data)
  const [welcomed, setWelcomed] = useState(false)
  const fresh =
    s.screen === 'home' &&
    !welcomed &&
    channel.data != null &&
    !(channel.data.identity as { welcomed?: boolean } | undefined)?.welcomed &&
    projects.data != null &&
    projects.data.length === 0
  if (fresh) return <Welcome s={s} onDone={() => setWelcomed(true)} />
  /*
   * A project still being prepared has no plan yet, so none of its lane's screens has anything
   * to show. Opened from the list, or restored onto one of them by a reload, it shows its
   * progress instead — the brief's own working view — and its screen once it is ready.
   */
  if (preparing && s.screen !== 'recipe' && stepsFor(s.recipe).includes(s.screen)) {
    return <Brief s={s} onNext={() => s.go(afterBrief(s.recipe))} />
  }
  switch (s.screen) {
    case 'home':
      return (
        <Home
          s={s}
          onOpen={(id, recipe, exported) => openProject(s, id, recipe, exported)}
          onNew={() => s.go('start')}
        />
      )
    case 'start':
      return <Start s={s} onNext={() => s.go('recipe')} />
    case 'recipe':
      return (
        //: The lane's own next step, from its funnel — see `afterBrief`.
        <Brief s={s} onNext={() => s.go(afterBrief(s.recipe))} />
      )
    case 'script':
      //: A generated video's story is read, cast and drawn on its own screen.
      return s.tool ? <Story s={s} /> : <Script s={s} />
    case 'preview':
      //: The editor plays the video now; the old preview screen is this one.
      return <Board s={s} />
    case 'scene':
      return <SceneDetail s={s} />
    case 'clips':
      return <Clips s={s} onNext={() => s.go('captions')} />
    case 'captions':
      return <Captions s={s} />
    case 'deliver':
      return <Deliver s={s} />
    case 'projects':
      return (
        <Projects
          onOpen={(id, recipe, exported) => openProject(s, id, recipe, exported)}
          onNew={() => s.go('start')}
        />
      )
    case 'identity':
      return <Identity s={s} />
    case 'credits':
      return <Credits balance={s.balanceKnown ? s.balance : null} onBuy={s.buy} />
    case 'voice':
      return <Voice s={s} />
    case 'voices':
      return <VoiceLibrary s={s} />
    case 'auth':
      return <Auth onDone={s.signIn} />
    case 'profile':
      return <Profile s={s} onSignOut={s.signOut} />
    case 'split':
      return <Split s={s} />
    case 'generate':
      //: Paused: a saved link or a stale tab lands on Home instead.
      if (GENERATE_PAUSED) {
        return (
          <Home
            s={s}
            onOpen={(id, recipe, exported) => openProject(s, id, recipe, exported)}
            onNew={() => s.go('start')}
          />
        )
      }
      return <Generate s={s} />
    default:
      return <Board s={s} />
  }
}

/** Shared scaffold so every screen gets the same scroll region and action bar. */
export function View({
  children,
  center = false,
  mid = false,
  wide = false,
  full = false,
  action,
}: {
  children: ReactNode
  center?: boolean
  mid?: boolean
  /** Two working panels side by side. The reading measure is wrong for an editor. */
  wide?: boolean
  /**
   * An editor that owns the window: full width, full height, and it does its own scrolling.
   *
   * A reading measure and a page scroll are right for a screen you read and wrong for one you
   * work in — they leave the thing being worked on small and stranded, and give the page a
   * scrollbar next to the panel's own.
   */
  full?: boolean
  action?: ReactNode
}) {
  return (
    <>
      <div className={`view${center ? ' center' : ''}${full ? ' full' : ''}`}>
        <div
          className={`view-inner${mid ? ' mid' : ''}${wide ? ' wide' : ''}${full ? ' full' : ''}`}
        >
          {children}
        </div>
      </div>
      {action ? <div className="actionbar">{action}</div> : <div />}
    </>
  )
}

export function Head({ kicker, title, lede }: { kicker: string; title: string; lede?: string }) {
  return (
    <div className="hd">
      <div className="kicker">{kicker}</div>
      <h1 className="big">{title}</h1>
      {lede ? <p className="lede">{lede}</p> : null}
    </div>
  )
}

/**
 * The credit balance, counting to a new value instead of jumping to it.
 *
 * A spend is the moment a creator should notice the number move — 500 to 498 flicked over
 * unseen, which is how "credits don't go down" gets reported. It counts over a third of a
 * second and glows while it does; with reduced motion it simply changes.
 */
function Balance({ value }: { value: number }) {
  const [shown, setShown] = useState(value)
  const [moving, setMoving] = useState<'down' | 'up' | null>(null)
  const from = useRef(value)
  useEffect(() => {
    const start = from.current
    from.current = value
    if (start === value) return
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
      setShown(value)
      return
    }
    setMoving(value < start ? 'down' : 'up')
    const began = performance.now()
    let frame = 0
    const step = (now: number) => {
      const t = Math.min(1, (now - began) / 360)
      const eased = 1 - (1 - t) ** 3
      setShown(Math.round(start + (value - start) * eased))
      if (t < 1) frame = requestAnimationFrame(step)
      else window.setTimeout(() => setMoving(null), 500)
    }
    frame = requestAnimationFrame(step)
    return () => cancelAnimationFrame(frame)
  }, [value])
  return (
    <span className="balance" data-moving={moving ?? undefined}>
      {shown}
    </span>
  )
}
