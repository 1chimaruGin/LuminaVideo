/**
 * Account.
 *
 * Deliberately quiet. These are settings that must exist and should never compete with the
 * work — so they read as lists, and the only emphasis is on the thing a creator actually
 * checks here, which is what they have made.
 */
import type { ReactNode } from 'react'

import { useProjects, useSession } from '../../api/queries'
import type { Studio } from '../live'
import { View } from '../Shell'

/** The server's support address (`lumina.api.failures.SUPPORT`). */
const SUPPORT = 'support@lumina-video.app'

/** The marketing site, where the Privacy policy and the Terms live. */
const SITE = 'https://lumina-video.app'

/** Up to two initials, from the name's first and last words; a single word gives one. */
function initials(name: string): string {
  // Code points, not UTF-16 units, so a name starting with an emoji or astral letter keeps it whole.
  const firsts = name.split(/\s+/).filter(Boolean).map((w) => [...w][0] ?? '')
  if (!firsts.length) return '?'
  return [firsts[0], firsts.length > 1 ? firsts.at(-1) : ''].join('').toUpperCase()
}

export function Profile({ s, onSignOut }: { s: Studio; onSignOut: () => void }) {
  // The header and stats used to be literals — "Sam Rivera", 47 published, 2 series — shown to
  // every account. They come from the session and the project list now, as the menu's do.
  const session = useSession().data
  const projects = useProjects().data ?? []
  const email = session?.email ?? ''
  const name = session?.display_name?.trim() || s.channel?.name?.trim() || email.split('@')[0] || ''
  // `exported` is the list of shapes with a finished file; an empty one is still truthy.
  const exported = projects.filter((p) => p.exported?.length).length
  const balance = s.balanceKnown ? String(s.balance) : '—'

  return (
    <View>
      <div className="acct">
        <div className="acct-head">
          <span className="avatar" aria-hidden="true">
            {initials(name)}
          </span>
          <div className="acct-who">
            <h1>{name || 'Your account'}</h1>
            {/* The beta has one plan, and every account is on it. */}
            <span>{[email, 'free plan, open beta'].filter(Boolean).join(' · ')}</span>
          </div>
        </div>

        {/* Each number opens the screen that holds it. Videos rather than series: a channel is
            one series, so that count was always 1. */}
        <div className="acct-stats">
          <Stat value={projects.length} label="Videos" onClick={() => s.go('projects')} />
          <Stat value={exported} label="Exported" onClick={() => s.go('projects')} />
          <Stat value={balance} label="Credits" coin onClick={() => s.go('credits')} />
        </div>

        {/*
         * Not built yet, and drawn anyway.
         *
         * Disabled with the reason in words rather than hidden: a settings page missing what
         * everyone expects reads as broken, and one whose rows silently do nothing teaches
         * people to stop trusting the rows that work.
         */}
        <section className="card acct-card" aria-label="Sign-in and settings">
          {/* The session does not say which way this account signed in, and linking another
              provider from here is not built: the row is drawn, its button off. */}
          <Soon label="Signed in with">
            <button type="button" className="btn sm quiet" disabled title="Not built yet">
              Add GitHub
            </button>
          </Soon>
          <Soon label="Password">
            <button type="button" className="btn sm quiet" disabled title="Not built yet">
              Change
            </button>
          </Soon>
          <Soon
            label="Email me when an export is ready"
            detail="So you can close the tab while it works"
          >
            <span
              className="acct-switch"
              role="switch"
              aria-checked="false"
              aria-disabled="true"
              aria-label="Email me when an export is ready"
              title="Not built yet"
            />
          </Soon>
          {/* The Studio speaks English only for now; the choice is drawn so it is plain that
              it is coming, and cannot be changed to something that is not there. */}
          <Soon label="Studio language" soon="English only for now">
            <select
              className="acct-select"
              disabled
              value="en"
              aria-label="Studio language"
              title="Not built yet"
            >
              <option value="en">English</option>
            </select>
          </Soon>
        </section>

        <section className="card acct-card" aria-label="Privacy and data">
          <a className="acct-row" href={`${SITE}/privacy`} target="_blank" rel="noreferrer">
            <span className="acct-row-label">
              <span>Privacy and terms</span>
            </span>
            <span className="acct-row-end" aria-hidden="true">
              →
            </span>
          </a>
          <a className="acct-row" href={`mailto:${SUPPORT}`}>
            <span className="acct-row-label">
              <span>Help</span>
            </span>
            <span className="acct-row-end">{SUPPORT}</span>
          </a>
          <Soon label="Download my data">
            <button type="button" className="btn sm quiet" disabled title="Not built yet">
              Request
            </button>
          </Soon>
          <Soon label="Delete my account" bad>
            <button type="button" className="btn sm quiet" disabled title="Not built yet" data-bad>
              Delete…
            </button>
          </Soon>
        </section>
        {/* What the privacy policy already promises, so the two rows above are not a dead end. */}
        <p className="acct-note">
          Until those two are built, write to <a href={`mailto:${SUPPORT}`}>{SUPPORT}</a> from
          this account's address for a copy of your data, or to have it deleted.
        </p>

        <button type="button" className="btn acct-out" onClick={onSignOut}>
          Sign out
        </button>
      </div>
    </View>
  )
}

function Stat({
  value,
  label,
  coin = false,
  onClick,
}: {
  value: number | string
  label: string
  /** Credits: the one number in gold. */
  coin?: boolean
  onClick: () => void
}) {
  return (
    <button
      type="button"
      className="tile acct-stat"
      data-coin={coin || undefined}
      onClick={onClick}
    >
      <b>{value}</b>
      <span>{label}</span>
    </button>
  )
}

/** A row for something not built yet: its control, off, and the reason in plain words. */
function Soon({
  label,
  detail,
  soon = 'Not built yet',
  bad = false,
  children,
}: {
  label: string
  detail?: string
  /** The reason, when it is something more particular than not being built. */
  soon?: string
  /** Destructive once it works; drawn in red now so the page does not change shape later. */
  bad?: boolean
  children: ReactNode
}) {
  return (
    <div className="acct-row" title={soon} data-bad={bad || undefined}>
      <span className="acct-row-label">
        <span>{label}</span>
        {detail ? <small>{detail}</small> : null}
      </span>
      <span className="acct-row-end">
        <span className="acct-soon">{soon}</span>
        {children}
      </span>
    </div>
  )
}
