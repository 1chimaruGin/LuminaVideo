/**
 * The menu sheet.
 *
 * Everything outside the funnel lives here. It is a sheet rather than a rail so it cannot
 * become the flat tool menu the brief rules out — you open it deliberately, do one thing,
 * and it goes away.
 */
import { useEffect, useState } from 'react'

import { useJobs, useProjects, useSession } from '../../api/queries'
import markUrl from '../../assets/lumina-disc.png'
import { Beta } from '../Beta'
import type { Screen } from '../data'
import type { Studio } from '../live'
import { IconClock, IconClose, IconCoin, IconGrid, IconHome, IconMic, IconUser, IconWand } from '../icons'
import { Jobs } from './Jobs'

/** Where help goes, and the pages the footer points at. */
const SUPPORT = 'support@lumina-video.app'
const SITE = 'https://lumina-video.app'

/**
 * The rows, and what each one shows on the right.
 *
 * `after` is a function of the real state rather than a string, because it used to be a set
 * of literals — "4" videos, "Ready", "Sam Rivera" — that were true of nobody. A menu that
 * confidently reports someone else's name is worse than one that reports nothing.
 *
 * Activity is the one row that is not a screen: it opens the work-in-progress sheet in place
 * of this one, so the way back is the same gesture that brought you here.
 */
const ITEMS: { id: Screen | 'activity'; label: string; Icon: typeof IconHome }[] = [
  { id: 'home', label: 'Home', Icon: IconHome },
  { id: 'projects', label: 'Your videos', Icon: IconGrid },
  { id: 'activity', label: 'Activity', Icon: IconClock },
  { id: 'identity', label: 'Identity kit', Icon: IconWand },
  { id: 'voice', label: 'Your voice', Icon: IconMic },
  { id: 'credits', label: 'Credits', Icon: IconCoin },
  { id: 'profile', label: 'Account', Icon: IconUser },
]

export function Menu({ s, onClose }: { s: Studio; onClose: () => void }) {
  const [view, setView] = useState<'menu' | 'activity'>('menu')
  const projects = useProjects()
  const session = useSession().data
  //: The same work the header's button shows, so the count here and the list it opens agree.
  const jobs = useJobs(s.projectId)
  const email = session?.email ?? ''
  const who =
    session?.display_name?.trim() || s.channel?.name?.trim() || email.split('@')[0] || 'Your channel'
  const made = projects.data?.length ?? 0
  const working = (jobs.data ?? []).filter((j) => j.status === 'running' || j.status === 'queued')
  const voiceReady = s.voiceReady

  // Escape closes: a sheet that can only be dismissed by pointer is a trap on desktop.
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [onClose])

  if (view === 'activity') {
    return <Jobs onClose={onClose} onBack={() => setView('menu')} projectId={s.projectId} />
  }

  const after = (id: string) => {
    switch (id) {
      case 'projects':
        return made ? <span className="mn-after">{made}</span> : null
      case 'activity':
        return working.length ? (
          <span className="mn-working">
            <i />
            {working.length} working
          </span>
        ) : null
      case 'voice':
        return (
          <span className={`mn-after${voiceReady ? ' good' : ''}`}>
            {voiceReady ? 'Ready' : 'Not set up'}
          </span>
        )
      case 'credits':
        return (
          <span className="mn-after gold">
            {s.balanceKnown ? s.balance.toLocaleString() : '—'}
          </span>
        )
      default:
        return null
    }
  }

  return (
    <>
      <div className="scrim" onClick={onClose} />
      <aside className="sheet mn-sheet" role="dialog" aria-label="Menu">
        <div className="grab" />
        <div className="mn-top">
          <span className="mn-brand">
            <img src={markUrl} alt="" />
            <span>
              <b>Lumina</b>
              <small>Creator Studio</small>
            </span>
            <Beta />
          </span>
          <button className="iconbtn" onClick={onClose} aria-label="Close">
            <IconClose size={18} />
          </button>
        </div>

        <nav className="mn-nav" aria-label="Studio">
          {ITEMS.map(({ id, label, Icon }) => (
            <button
              key={id}
              type="button"
              className="mn-item"
              aria-current={id === s.screen ? 'page' : undefined}
              onClick={() => {
                if (id === 'activity') return setView('activity')
                s.go(id)
                onClose()
              }}
            >
              <Icon size={18} />
              <span className="mn-label">{label}</span>
              {after(id)}
            </button>
          ))}
        </nav>

        <div className="mn-fill" />

        <div className="card mn-me">
          <button
            type="button"
            className="mn-me-who"
            onClick={() => {
              s.go('profile')
              onClose()
            }}
            title="Account"
          >
            <span className="mn-avatar" aria-hidden="true">
              {(who[0] ?? '?').toUpperCase()}
            </span>
            <span className="mn-me-text">
              <b>{who}</b>
              <span>
                Free plan · {made === 1 ? '1 video' : `${made} videos`}
              </span>
            </span>
          </button>
          <button
            type="button"
            className="btn quiet sm"
            onClick={() => {
              onClose()
              s.signOut()
            }}
          >
            Sign out
          </button>
        </div>

        <p className="mn-foot">
          <a href={`mailto:${SUPPORT}`}>Help</a>
          {' · '}
          <a href={`${SITE}/privacy`} target="_blank" rel="noopener noreferrer">
            Privacy
          </a>
          {' · '}
          <a href={`${SITE}/terms`} target="_blank" rel="noopener noreferrer">
            Terms
          </a>
          {' · '}
          <span>© 2026 Lumina</span>
        </p>
      </aside>
    </>
  )
}
