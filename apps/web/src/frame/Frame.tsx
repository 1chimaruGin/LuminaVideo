/**
 * The Studio's frame: the Theme behind, one glass window with the top bar, and the footer.
 *
 * Every rebuilt screen draws inside it. The bar is the same on all of them — the mark, the five
 * places, then Theme, credits and you — so moving between places changes only the window's
 * contents, and the browser's view transition cross-fades just that.
 *
 * On a phone the five places move to a bar at the bottom, under the thumb.
 */
import { useEffect, type ReactNode } from 'react'

import { useSession } from '../api/queries'
import markUrl from '../assets/lumina-disc-320.webp'
import type { Screen } from '../app/data'
import type { Studio } from '../app/live'
import { Toasts } from '../app/toasts'
import { startTask } from '../features/home/tasks'
import { ConnectionBanner } from '../app/Trouble'
import { AvatarFace } from '../ui/Avatar'
import { IconCreate, IconHome, IconLibrary, IconMic, IconProjects } from '../ui/icons'
import { Backdrop, ThemePicker, useTheme } from './Theme'
import '../ui/tokens.css'
import '../ui/ui.css'
import './frame.css'

/** The five places. `soon` is one still being built: shown, so the shape is clear, but shut. */
const PLACES: { id: string; name: string; icon: () => ReactNode; go?: Screen; soon?: boolean }[] = [
  { id: 'home', name: 'Home', icon: IconHome, go: 'home' },
  { id: 'projects', name: 'Projects', icon: IconProjects, go: 'projects' },
  { id: 'series', name: 'Create', icon: IconCreate, go: 'series' },
  { id: 'voice', name: 'Voice', icon: IconMic, go: 'voice' },
  { id: 'library', name: 'Library', icon: IconLibrary, go: 'library' },
]

/** Which place a screen belongs to, for the bar's highlight. */
const PLACE_OF: Partial<Record<Screen, string>> = {
  home: 'home',
  generate: 'home',
  projects: 'projects',
  voice: 'voice',
  voices: 'voice',
  library: 'library',
  series: 'series',
  identity: 'library',
}

const SITE = 'https://lumina-video.app'
const SUPPORT = 'support@lumina-video.app'

export function Frame({
  s,
  title,
  bare = false,
  inside = false,
  children,
}: {
  s: Studio
  /** For the browser tab. Home leaves it as the Studio's own name. */
  title?: string
  /** Signed out: the Theme and the window, without the bar, the places or the footer. */
  bare?: boolean
  /** Inside a video: no footer under it and no tab bar over it on a phone — the editor and its
   *  steps need the whole height, and their own bar has the way back. */
  inside?: boolean
  children: ReactNode
}) {
  const { theme, choose } = useTheme()
  const session = useSession().data
  const initials = initialsOf(session?.display_name || s.channel?.name || session?.email || '')

  useEffect(() => {
    document.title = title ? `${title} · Lumina Studio` : 'Lumina Studio'
  }, [title])

  return (
    <div className="lv fr" data-inside={inside || undefined}>
      <Backdrop theme={theme} />
      <div className="fr-stage">
        <main className="fr-win">
          {bare ? null : (
            <header className="fr-top">
              <button className="fr-logo" type="button" onClick={() => s.go('home')}>
                <img src={markUrl} alt="" width="30" height="30" />
                Lumina
              </button>
              <Places s={s} className="fr-nav" />
              <span className="fr-sp" />
              <ThemePicker theme={theme} onChoose={choose} />
              <button type="button" className="ui-chip fr-credits" onClick={() => s.go('credits')}>
                <i aria-hidden="true" />
                {/* A dash, not 0, until the balance has arrived: 0 says the credits are gone. */}
                {s.balanceKnown
                  ? `${s.balance.toLocaleString('en')} credit${s.balance === 1 ? '' : 's'}`
                  : '— credits'}
              </button>
              <button
                type="button"
                className="fr-me"
                onClick={() => s.go('profile')}
                aria-label="Your profile"
              >
                <AvatarFace picture={session?.avatar_asset_id} initials={initials} />
              </button>
            </header>
          )}
          <ConnectionBanner />
          {children}
        </main>
        {bare || inside ? null : <Footer s={s} />}
      </div>
      {/* On a phone the places sit under the thumb. Outside the window on purpose: its glass
          blur makes it the box a fixed bar is placed in, which put the bar at its bottom. */}
      {bare || inside ? null : <Places s={s} className="fr-tabbar" />}
      <Toasts onCredits={() => s.go('credits')} />
    </div>
  )
}

/** The five places, as the top bar's pill or the phone's tab bar. */
function Places({ s, className }: { s: Studio; className: string }) {
  const here = PLACE_OF[s.screen]
  return (
    <nav className={className} aria-label="Studio">
      {PLACES.map((p) => (
        <button
          key={p.id}
          type="button"
          aria-current={p.id === here ? 'page' : undefined}
          disabled={p.soon}
          title={p.soon ? `${p.name} is being built` : undefined}
          onClick={() => p.go && s.go(p.go)}
        >
          <p.icon />
          <span>{p.name}</span>
        </button>
      ))}
    </nav>
  )
}

/** "Kyi Thar Hein" → "KT"; one name gives its first letter. */
function initialsOf(name: string): string {
  const words = name
    .trim()
    .split(/[\s@._-]+/)
    .filter(Boolean)
  return ((words[0]?.[0] ?? '?') + (words.length > 1 ? (words[1]?.[0] ?? '') : '')).toUpperCase()
}

/**
 * The footer. Only places that exist: the tasks, help by email, pricing on the Credits page,
 * and the site's privacy and terms pages.
 */
function Footer({ s }: { s: Studio }) {
  const task = (recipe: string) => () => {
    s.setProjectId(null)
    s.setRecipe(recipe)
    s.go('recipe')
  }
  return (
    <footer className="fr-foot">
      <div className="fr-foot-top">
        <div className="fr-foot-brand">
          <span className="fr-logo">
            <img src={markUrl} alt="" width="30" height="30" />
            Lumina
          </span>
          <p>
            The AI studio for short videos. Stories, explainers, subtitles, dubbing and voices, in
            the languages your viewers speak.
          </p>
        </div>
        <nav className="fr-foot-cols" aria-label="Footer">
          <div>
            <h3>Make</h3>
            <button type="button" onClick={() => startTask(s, 'create')}>
              Create
            </button>
            <button type="button" onClick={task('subtitle_only')}>
              Subtitle
            </button>
            <button type="button" onClick={task('dub')}>
              Dub
            </button>
            <button type="button" onClick={task('recap')}>
              Recap
            </button>
            <button type="button" onClick={task('clip_long_video')}>
              Clip
            </button>
            <button type="button" onClick={task('narrate')}>
              Narrate
            </button>
          </div>
          <div>
            <h3>Help</h3>
            <a href={`mailto:${SUPPORT}`}>{SUPPORT}</a>
            <button type="button" onClick={() => s.go('credits')}>
              Pricing
            </button>
          </div>
          <div>
            <h3>Lumina</h3>
            <a href={SITE}>
              lumina-video.app
            </a>
            <a href={`${SITE}/privacy`}>
              Privacy
            </a>
            <a href={`${SITE}/terms`}>
              Terms
            </a>
          </div>
        </nav>
      </div>
      <div className="fr-foot-base">© {new Date().getFullYear()} Lumina. All rights reserved.</div>
    </footer>
  )
}
