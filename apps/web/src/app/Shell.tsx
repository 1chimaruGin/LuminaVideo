/**
 * The flow.
 *
 * Three fixed regions: context on top, the work in the middle, the one action at the bottom
 * in the thumb zone. Navigation is progress through the funnel — Start, Recipe, Storyboard,
 * Deliver — shown as four segments rather than a menu. Anything outside the funnel opens as
 * a sheet, so it stays a detour instead of becoming a rail.
 */
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react'

import { afterBrief, homeFor, stepsFor, type Screen } from './data'
import { useLiveStudio, type Studio } from './live'
import { Beta } from './Beta'
import markUrl from '../assets/lumina-disc.png'
import { Menu } from './screens/Menu'
import { Home } from './screens/Home'
import { Start } from './screens/Start'
import { Brief } from './screens/Brief'
import { Board } from './screens/Board'
import { Deliver } from './screens/Deliver'
import { Projects } from './screens/Projects'
import { Identity } from './screens/Identity'
import { Credits } from './screens/Credits'
import { Voice } from './screens/Voice'
import { Auth } from './screens/Auth'
import { Profile } from './screens/Profile'
import { Script } from './screens/Script'
import { Preview } from './screens/Preview'
import { SceneDetail } from './screens/Scene'
import { Clips } from './screens/Clips'
import { Captions } from './screens/Captions'
import { Jobs } from './screens/Jobs'
import { Welcome } from './screens/Welcome'
import { VoiceLibrary } from './screens/VoiceLibrary'
import { useChannel, useProjects } from '../api/queries'
import { Toasts } from './toasts'
import { ConnectionBanner, ErrorBoundary, LoadError } from './Trouble'
import { IconBack, IconCoin, IconGrid, IconHome, IconMenu, IconPlus, IconRefresh } from './icons'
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

export function App() {
  const s = useLiveStudio()
  const [menu, setMenu] = useState(false)
  const [slot, setSlot] = useState<HTMLElement | null>(null)
  const [jobs, setJobs] = useState(false)

  // Per lane, because the lanes do not walk the same screens.
  const steps = stepsFor(s.recipe)
  const step = steps.indexOf(s.screen)
  const inFunnel = step >= 0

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
        * Slim whenever a screen puts something in the header's slot — the pipeline pages do
        * (Words, Edit, Exported) — and then the step bar under it is hidden, since the
        * pipeline says the same thing. Decided in CSS (`:has`), not by a list of screens here.
        */}
      <header className={inFunnel ? 'topbar funnel' : 'topbar'}>
        {/*
          * Back and the mark, not back OR the mark.
          *
          * The brand used to be swapped out for the back button, so it appeared on exactly
          * one screen and vanished the moment anyone navigated — which reads as a different
          * app rather than a page of the same one. The wordmark drops away on a narrow
          * screen; the mark never does.
          */}
        <div className="lead">
          {s.canGoBack ? (
            <button className="iconbtn" onClick={s.back} aria-label="Back">
              <IconBack size={20} />
            </button>
          ) : null}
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
          {/*
           * The way around, in view. The mark was the only way home and nothing said it was
           * one; the menu held the rest behind a tap. Three destinations cover what anyone
           * does between videos, so they sit in the bar — words on a desk, icons on a phone.
           */}
          <nav className="topnav" aria-label="Studio">
            <button onClick={() => s.go('home')} aria-current={s.screen === 'home' ? 'page' : undefined} title="Home">
              <IconHome size={17} />
              <span>Home</span>
            </button>
            <button onClick={() => s.go('projects')} aria-current={s.screen === 'projects' ? 'page' : undefined} title="Your videos">
              <IconGrid size={17} />
              <span>Your videos</span>
            </button>
            <button onClick={() => s.go('start')} aria-current={s.screen === 'start' ? 'page' : undefined} title="New video">
              <IconPlus size={17} />
              <span>New video</span>
            </button>
          </nav>
        </div>

        {/*
          * The project's name, once there is a project *and* you are working on it.
          *
          * Before that it said "Untitled" — the placeholder the studio falls back to — which
          * put a meaningless word at the top of the first screen anyone sees. A screen with
          * nothing to name says what it is instead.
          *
          * Not on Start, even when a project is remembered. Start is the first step of every
          * funnel, so `inFunnel` is true there, and the id survives a reload — which put the
          * *previous* video's title above the screen where you choose the next one. Picking a
          * task clears it, but reading the screen comes first, and until then the header was
          * naming something you had already moved on from.
          */}
        {/* Nothing on Home: the brand is beside it and the channel's name is the heading
            below, so "Studio" in the middle of the bar only repeated them. */}
        {s.screen === 'home' ? (
          <div className="who" aria-hidden="true" />
        ) : (
          <div className="who">
            {inFunnel && s.projectId && s.screen !== 'start' ? (
              <ProjectName key={s.projectId} name={s.project} onRename={s.renameProject} />
            ) : (
              <b>{TITLES[s.screen]}</b>
            )}
            <span className={inFunnel ? 'who-step' : 'who-brand'}>
              {inFunnel ? `Step ${step + 1} of ${steps.length}` : 'Creator Studio'}
            </span>
          </div>
        )}

        <div className="topbar-slot" ref={setSlot} />


        <button
          className="iconbtn"
          onClick={() => setJobs(true)}
          aria-label="Work in progress"
          title="Work in progress"
        >
          <IconRefresh size={19} />
        </button>
        <button className="pill" onClick={() => s.go('credits')} title="Credits">
          <IconCoin size={16} />
          {/* A dash, not 0, when the balance has never arrived: 0 says the credits are gone. */}
          {s.balanceKnown ? <Balance value={s.balance} /> : <span className="balance">—</span>}
        </button>
        <button className="iconbtn" onClick={() => setMenu(true)} aria-label="Menu">
          <IconMenu size={20} />
        </button>
      </header>

      {inFunnel ? (
        <div className="steps" aria-hidden="true">
          {steps.map((id, i) => (
            <span key={id} className={`step ${i < step ? 'done' : i === step ? 'now' : ''}`}>
              <i />
            </span>
          ))}
        </div>
      ) : (
        <div />
      )}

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
          <b>The original video was removed after a long time without use.</b> Your finished
          videos are still here to download. To edit or export this one again, start a new
          video from the same file.
        </p>
      ) : null}

      {/* Around the screen and not the header, so a screen that throws leaves the way
          out — the mark, the nav, the menu — still on screen. */}
      <TopbarSlot.Provider value={slot}>
        <ErrorBoundary resetKey={s.screen}>
          <Screen s={s} />
        </ErrorBoundary>
      </TopbarSlot.Provider>

      {/*
        * On a phone the way around moves to the thumb: five tabs at the bottom, the new-video
        * button raised in the middle. Not inside a video — the editor and its steps need the
        * whole height, and their own bar says where you are.
        */}
      {inFunnel ? null : (
        <nav className="tabbar" aria-label="Studio">
          <button onClick={() => s.go('home')} aria-current={s.screen === 'home' ? 'page' : undefined}>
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
            <span>{s.balanceKnown ? s.balance.toLocaleString() : 'Credits'}</span>
          </button>
          <button
            onClick={() => s.go('profile')}
            aria-current={s.screen === 'profile' ? 'page' : undefined}
          >
            <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true">
              <circle cx="10" cy="7" r="3.5" stroke="currentColor" strokeWidth="1.5" />
              <path d="M3.5 17a6.5 6.5 0 0113 0" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
            </svg>
            <span>You</span>
          </button>
        </nav>
      )}

      <Toasts onCredits={() => s.go('credits')} />

      {menu ? <Menu s={s} onClose={() => setMenu(false)} /> : null}
      {jobs ? <Jobs onClose={() => setJobs(false)} projectId={s.projectId} /> : null}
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
  captions: 'Subtitles',
  start: 'New short',
  recipe: 'Your brief',
  board: 'Storyboard',
  deliver: 'Deliver',
  projects: 'Your videos',
  identity: 'Identity kit',
  credits: 'Credits',
  voice: 'Voice setup',
  voices: 'Voices',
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
function openProject(s: Studio, id: string, recipe: string, exported: boolean) {
  s.setProjectId(id)
  s.go(exported ? 'deliver' : homeFor(recipe))
}

function Screen({ s }: { s: Studio }) {
  /*
   * A new account is welcomed once, before its first home screen: no videos yet, and the
   * channel not marked as welcomed. Skipping counts — the mark is set either way — so this is
   * never shown twice, and an account that already has videos never sees it at all.
   */
  const channel = useChannel()
  const projects = useProjects()
  const [welcomed, setWelcomed] = useState(false)
  const fresh =
    s.screen === 'home' &&
    !welcomed &&
    channel.data != null &&
    !(channel.data.identity as { welcomed?: boolean } | undefined)?.welcomed &&
    projects.data != null &&
    projects.data.length === 0
  if (fresh) return <Welcome s={s} onDone={() => setWelcomed(true)} />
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
      return <Script s={s} />
    case 'preview':
      return <Preview s={s} />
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
        <div className={`view-inner${mid ? ' mid' : ''}${wide ? ' wide' : ''}${full ? ' full' : ''}`}>
          {children}
        </div>
      </div>
      {action ? <div className="actionbar">{action}</div> : <div />}
    </>
  )
}

export function Head({
  kicker,
  title,
  lede,
}: {
  kicker: string
  title: string
  lede?: string
}) {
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
