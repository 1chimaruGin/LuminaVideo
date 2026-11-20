/**
 * The Studio, at the top.
 *
 * The app is being rebuilt screen by screen. A rebuilt screen draws in the new frame (`Frame`);
 * every other one still draws in the old shell, which is loaded — with its stylesheets — only
 * when one of its screens is opened. Each screen moves from the second list to the first as its
 * new version lands, and the old shell goes when the list is empty.
 */
import { lazy, Suspense, useEffect, type ReactNode } from 'react'

import { preparingOf, useChannel, useProject, useProjects } from '../api/queries'
import { SignIn } from '../features/auth/SignIn'
import { Home, taskInAddress } from '../features/home/Home'
import { Frame } from '../frame/Frame'
import { isLane } from '../features/make/lanes'
import { stepsFor, type Screen } from './data'
import { useLiveStudio, type Studio } from './live'
import { NEEDS_PROJECT } from './route'
import { ErrorBoundary, LoadError } from './Trouble'

const LegacyApp = lazy(() => import('./Shell').then((m) => ({ default: m.LegacyApp })))
//: Home is where most visits start, so it comes with the first download; the rest load when opened.
const Projects = lazy(() =>
  import('../features/projects/Projects').then((m) => ({ default: m.Projects })),
)
const Make = lazy(() => import('../features/make/Make').then((m) => ({ default: m.Make })))
const Voice = lazy(() => import('../features/voice/Voice').then((m) => ({ default: m.Voice })))
const Library = lazy(() =>
  import('../features/library/Library').then((m) => ({ default: m.Library })),
)
const Editor = lazy(() => import('../features/editor/Editor').then((m) => ({ default: m.Editor })))
const Export = lazy(() => import('../features/export/Export').then((m) => ({ default: m.Export })))
const Moments = lazy(() =>
  import('../features/export/Export').then((m) => ({ default: m.Moments })),
)
const Split = lazy(() => import('../features/split/Split').then((m) => ({ default: m.Split })))
const Combine = lazy(() =>
  import('../features/combine/Combine').then((m) => ({ default: m.Combine })),
)
const Series = lazy(() => import('../features/series/Series').then((m) => ({ default: m.Series })))
const Welcome = lazy(() => import('../features/home/Welcome').then((m) => ({ default: m.Welcome })))
const Profile = lazy(() =>
  import('../features/profile/Profile').then((m) => ({ default: m.Profile })),
)

/** The rebuilt screens. */
//: `voices` is the old voice library's address; the studio's Voice Creation is where it went.
//: `credits` is a section of Profile now: the credits pill opens Profile there.
const REBUILT: ReadonlySet<Screen> = new Set([
  'home',
  'projects',
  'voice',
  'voices',
  'profile',
  'credits',
  'library',
  'identity',
  'start',
  'series',
  'split',
  'combine',
  //: Generate is paused: its old address, from a saved link or a stale tab, opens Home.
  'generate',
])

/**
 * Whether this screen is drawn by the new frame: one of the rebuilt screens, a task's first step, or — while a video is
 * still being prepared — any step of its task, which shows the work until there is something to show.
 */
function isRebuilt(s: Studio, preparing: boolean): boolean {
  if (REBUILT.has(s.screen)) return true
  //: An explainer from the old Generate tool: watched and downloaded on Export, never the old editor.
  if (!isLane(s.recipe)) return Boolean(s.projectId) && NEEDS_PROJECT.has(s.screen)
  if (s.screen === 'captions' || s.screen === 'deliver' || s.screen === 'clips') return true
  //: A step this task does not have (a typed `#/p/<id>/board` on a subtitle project): its page.
  const steps = stepsFor(s.recipe)
  return s.screen === 'recipe' || !steps.includes(s.screen) || preparing
}

/** Each rebuilt screen, and the name its browser tab gets. */
function rebuilt(s: Studio, preparing: boolean): [ReactNode, string | undefined] {
  //: The editor once the video is ready; while it is prepared, the task page shows the work.
  if (isLane(s.recipe) && s.screen === 'captions' && !preparing) {
    return [<Editor key={s.projectId} s={s} />, s.project || 'Editor']
  }
  if (isLane(s.recipe) && s.screen === 'deliver' && !preparing) {
    return [<Export key={s.projectId} s={s} />, 'Export']
  }
  if (isLane(s.recipe) && s.screen === 'clips' && !preparing) {
    return [<Moments key={s.projectId} s={s} onNext={() => s.go('captions')} />, 'Moments']
  }
  if (!isLane(s.recipe) && s.projectId && NEEDS_PROJECT.has(s.screen)) {
    return [<Export key={s.projectId} s={s} />, s.project || 'Export']
  }
  if (isLane(s.recipe) && !REBUILT.has(s.screen)) {
    //: Keyed by the task, so another task's page starts with its own form.
    return [<Make key={s.recipe} s={s} lane={s.recipe} />, s.projectId ? s.project : 'New video']
  }
  switch (s.screen) {
    case 'projects':
      return [<Projects s={s} />, 'Projects']
    case 'voice':
    case 'voices':
      return [<Voice s={s} />, 'Voice']
    case 'series':
      return [<Series s={s} />, 'Create']
    case 'split':
      return [<Split s={s} />, 'Split into episodes']
    case 'combine':
      return [<Combine s={s} />, 'Combine videos']
    case 'library':
    case 'identity':
      return [<Library s={s} />, 'Library']
    case 'profile':
    case 'credits':
      return [<Profile s={s} />, 'Profile']
    default:
      return [<Home s={s} />, undefined]
  }
}

export function App() {
  const s = useLiveStudio()
  const preparing = Boolean(preparingOf(useProject(s.signedIn ? s.projectId : null).data))
  //: A saved session being checked: the night and the mark the page opened on (`index.html`).
  if (s.checking) return <Boot />
  if (!s.signedIn && !s.unreachable) {
    return (
      <Frame s={s} title="Sign in" bare>
        <SignIn onDone={s.signIn} />
      </Frame>
    )
  }
  //: A saved session the server could not be asked about: said as that, with a way to ask
  //: again — a sign-in form here would claim the session had gone when it may be fine.
  if (s.unreachable) {
    return (
      <Frame s={s} title="Can’t reach Lumina" bare>
        <div className="ui-broken" role="alert">
          <h1>Can’t reach Lumina</h1>
          <p>Check your connection. It tries again by itself every few seconds.</p>
          <LoadError
            error={s.sessionError}
            onRetry={s.retrySession}
            what="Lumina did not answer."
          />
        </div>
      </Frame>
    )
  }
  if (s.signedIn && isRebuilt(s, preparing)) return <Rebuilt s={s} preparing={preparing} />
  return <Legacy s={s} />
}

function Rebuilt({ s, preparing }: { s: Studio; preparing: boolean }) {
  /*
   * A new account is welcomed once, before its first home: no videos yet, and the channel not
   * marked as welcomed. Skipping marks it too, so it is never shown twice.
   */
  const channel = useChannel()
  const projects = useProjects()
  const fresh =
    s.screen === 'home' &&
    //: Sent to a tool (from the landing): the tool first; the welcome waits for a later home.
    !taskInAddress() &&
    channel.data != null &&
    !(channel.data.identity as { welcomed?: boolean } | undefined)?.welcomed &&
    projects.data?.length === 0
  //: A new screen opens at its top, not wherever the last one was left.
  const at = `${s.screen}:${s.projectId ?? ''}`
  useEffect(() => {
    window.scrollTo({ top: 0 })
  }, [at])
  const [screen, title] = fresh
    ? [<Welcome key="welcome" s={s} />, 'Welcome']
    : rebuilt(s, preparing)
  //: Inside a video — one of its steps, once it exists — as the old shell decided it: the
  //: editor and its steps need the whole height, and their own bar says where you are.
  const inside = Boolean(s.projectId) && s.screen !== 'start' && stepsFor(s.recipe).includes(s.screen)
  return (
    <Frame s={s} title={title} inside={inside}>
      {/* Around the screen, not the frame, so a screen that throws leaves the way out. Nothing
          while a screen's code arrives: the frame is already up, and it is usually a moment. */}
      <ErrorBoundary resetKey={s.screen}>
        <Suspense fallback={null}>{screen}</Suspense>
      </ErrorBoundary>
    </Frame>
  )
}

/** The old shell, fetched the first time it is needed. Its code is large; the mark shows meanwhile. */
function Legacy({ s }: { s: Studio }) {
  return (
    <Suspense fallback={<Boot />}>
      <LegacyApp s={s} />
    </Suspense>
  )
}

function Boot() {
  return (
    <div className="boot" aria-busy="true" aria-label="Opening Lumina">
      <img src="/icon-192.png" alt="" />
    </div>
  )
}
