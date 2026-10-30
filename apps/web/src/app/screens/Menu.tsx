/**
 * The menu sheet.
 *
 * Everything outside the funnel lives here. It is a sheet rather than a rail so it cannot
 * become the flat tool menu the brief rules out — you open it deliberately, do one thing,
 * and it goes away.
 */
import { useEffect, useState } from 'react'

import { useJobs, useProjects, useSession } from '../../api/queries'
import markUrl from '../../assets/lumina-disc-320.webp'
import { Beta } from '../Beta'
import type { Screen } from '../data'
import type { Studio } from '../live'
import { IconClose, IconGrid, IconHome, IconMic, IconUser } from '../icons'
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
  { id: 'activity', label: 'Activity', Icon: IconPulse },
  { id: 'identity', label: 'Identity kit', Icon: IconHalf },
  { id: 'voice', label: 'Your voice', Icon: IconMic },
  { id: 'credits', label: 'Credits', Icon: IconDot },
  { id: 'profile', label: 'Account', Icon: IconUser },
]

/*
 * Three marks drawn for this menu alone, as the board draws them: a pulse for work going on,
 * a half-lit disc for the look a channel keeps, and a coin's ring for credits.
 */
function IconPulse({ size = 18 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 20 20" fill="none" aria-hidden="true">
      <path
        d="M2 10h3l2-5 4 10 2-5h5"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  )
}
function IconHalf({ size = 18 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 20 20" fill="none" aria-hidden="true">
      <circle cx="10" cy="10" r="7" stroke="currentColor" strokeWidth="1.5" />
      <path d="M10 3a7 7 0 000 14" fill="currentColor" opacity=".35" />
    </svg>
  )
}
function IconDot({ size = 18 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 20 20" fill="none" aria-hidden="true">
      <circle cx="10" cy="10" r="7" stroke="currentColor" strokeWidth="1.5" />
      <circle cx="10" cy="10" r="2.5" fill="currentColor" />
    </svg>
  )
}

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
        return made ? <span className="mn-after count">{made}</span> : null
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
          <button className="btn quiet sm mn-close" onClick={onClose} aria-label="Close menu">
            <IconClose size={15} />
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
