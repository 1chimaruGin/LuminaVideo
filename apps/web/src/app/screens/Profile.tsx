/**
 * Account.
 *
 * Deliberately quiet. These are settings that must exist and should never compete with the
 * work — so they read as lists, and the only emphasis is on the thing a creator actually
 * checks here, which is what they have made.
 */
import { useState, type FormEvent, type ReactNode } from 'react'

import { downloadMyData } from '../../api/client'
import {
  useAccount,
  useChangePassword,
  useDeleteAccount,
  useGiveCredits,
  useLinkProvider,
  useProjects,
  useSession,
  useUnlinkProvider,
} from '../../api/queries'
import { messageOf } from '../../api/errors'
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

        <section className="card acct-card" aria-label="Sign-in and settings">
          <SignedInWith />
          <PasswordRow />
          {/* Off until an email service is connected: nothing can send the message yet. */}
          <Soon
            label="Email me when an export is ready"
            detail="So you can close the tab while it works"
            soon="Needs an email service"
          >
            <span
              className="acct-switch"
              role="switch"
              aria-checked="false"
              aria-disabled="true"
              aria-label="Email me when an export is ready"
              title="Needs an email service — not connected yet"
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
              title="English only for now"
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
          <DownloadRow />
          <DeleteRow email={email} onDeleted={onSignOut} />
        </section>

        <GiveCredits />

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

/** What a provider id is called. */
const PROVIDER_NAMES: Record<string, string> = { google: 'Google', github: 'GitHub', apple: 'Apple' }
const named = (id: string) => PROVIDER_NAMES[id] ?? id

/** Why a "join a provider" round trip came back, from `#/profile?linked=…`. */
function linkedOutcome(): string | null {
  const q = new URLSearchParams(window.location.hash.split('?')[1] ?? '')
  const linked = q.get('linked')
  if (!linked) return null
  if (linked === 'elsewhere') return 'That account is already joined to a different Lumina account.'
  if (linked === 'failed') return 'That did not go through. Try again.'
  return `${named(linked)} is joined — you can sign in with it now.`
}

/** The ways this account signs in, each removable unless it is the last; and the ones to add. */
function SignedInWith() {
  const account = useAccount()
  const link = useLinkProvider()
  const unlink = useUnlinkProvider()
  const [outcome] = useState(linkedOutcome)
  const a = account.data
  const ways = a ? a.linked.length + (a.has_password ? 1 : 0) : 0
  const error = link.error ?? unlink.error
  return (
    <div className="acct-row acct-row-tall">
      <span className="acct-row-label">
        <span>Signed in with</span>
        {outcome ? <small>{outcome}</small> : null}
        {error ? <small className="acct-error">{messageOf(error) ?? 'That did not work.'}</small> : null}
      </span>
      <span className="acct-row-end acct-ways">
        {a?.has_password ? <span className="chip acct-chip">Email and password</span> : null}
        {a?.linked.map((l) => (
          <span key={l.provider} className="chip acct-chip">
            {named(l.provider)}
            {/* Never the last way in: the server refuses that too, but the button need not offer it. */}
            {ways > 1 ? (
              <button
                type="button"
                aria-label={`Take ${named(l.provider)} off`}
                title={`Take ${named(l.provider)} off`}
                disabled={unlink.isPending}
                onClick={() => unlink.mutate(l.provider)}
              >
                ×
              </button>
            ) : null}
          </span>
        ))}
        {a?.linkable.map((p) => (
          <button
            key={p.id}
            type="button"
            className="btn sm quiet"
            disabled={link.isPending}
            onClick={() => link.mutate(p.id)}
          >
            Add {p.name}
          </button>
        ))}
        {a && !a.linkable.length && !a.linked.length ? (
          <span className="acct-soon" title="No Google or GitHub app is set up on this server yet">
            Google and GitHub are not set up yet
          </span>
        ) : null}
      </span>
    </div>
  )
}

/** Change it, or set a first one: an account made with Google or GitHub has none. */
function PasswordRow() {
  const account = useAccount()
  const change = useChangePassword()
  const [open, setOpen] = useState(false)
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [done, setDone] = useState(false)
  const has = account.data?.has_password ?? true
  const submit = (e: FormEvent) => {
    e.preventDefault()
    change.mutate(
      { ...(has ? { current } : {}), new: next },
      {
        onSuccess: () => {
          setOpen(false)
          setCurrent('')
          setNext('')
          setDone(true)
        },
      },
    )
  }
  return (
    <div className="acct-row acct-row-tall">
      <span className="acct-row-label">
        <span>Password</span>
        {done ? <small>Changed. Use the new one next time you sign in.</small> : null}
        {!has && !done ? <small>None yet — you sign in with a provider</small> : null}
      </span>
      {open ? (
        <form className="acct-form" onSubmit={submit}>
          {has ? (
            <input
              type="password"
              autoComplete="current-password"
              placeholder="Current password"
              aria-label="Current password"
              value={current}
              onChange={(e) => setCurrent(e.target.value)}
              required
            />
          ) : null}
          <input
            type="password"
            autoComplete="new-password"
            placeholder="New password · 8 or more"
            aria-label="New password"
            minLength={8}
            value={next}
            onChange={(e) => setNext(e.target.value)}
            required
          />
          {change.error ? (
            <small className="acct-error">{messageOf(change.error) ?? 'That did not work.'}</small>
          ) : null}
          <span className="acct-form-actions">
            <button type="button" className="btn sm quiet" onClick={() => setOpen(false)}>
              Cancel
            </button>
            <button type="submit" className="btn sm primary" disabled={change.isPending || next.length < 8}>
              {change.isPending ? 'Saving…' : 'Save'}
            </button>
          </span>
        </form>
      ) : (
        <span className="acct-row-end">
          <button
            type="button"
            className="btn sm quiet"
            onClick={() => {
              setDone(false)
              setOpen(true)
            }}
          >
            {has ? 'Change' : 'Set a password'}
          </button>
        </span>
      )}
    </div>
  )
}

/** Everything the account holds, as one file — fetched with the session, saved by the browser. */
function DownloadRow() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  return (
    <div className="acct-row">
      <span className="acct-row-label">
        <span>Download my data</span>
        <small>{error ?? 'Your videos’ words, settings and credit history, as one file'}</small>
      </span>
      <span className="acct-row-end">
        <button
          type="button"
          className="btn sm quiet"
          disabled={busy}
          onClick={() => {
            setBusy(true)
            setError(null)
            downloadMyData()
              .catch((e: unknown) => setError(e instanceof Error ? e.message : 'That did not work.'))
              .finally(() => setBusy(false))
          }}
        >
          {busy ? 'Gathering…' : 'Download'}
        </button>
      </span>
    </div>
  )
}

/**
 * Leaving. Typed, not clicked: the account's email, and its password when it has one — so a
 * tap in the wrong place cannot do it.
 */
function DeleteRow({ email, onDeleted }: { email: string; onDeleted: () => void }) {
  const account = useAccount()
  const remove = useDeleteAccount()
  const [open, setOpen] = useState(false)
  const [typed, setTyped] = useState('')
  const [password, setPassword] = useState('')
  const has = account.data?.has_password ?? true
  const matches = typed.trim().toLowerCase() === email.toLowerCase() && email !== ''
  return (
    <div className="acct-row acct-row-tall" data-bad>
      <span className="acct-row-label">
        <span>Delete my account</span>
        {open ? (
          <small>
            Your videos, their files, your voice and your credits go for good. There is no undo.
          </small>
        ) : null}
      </span>
      {open ? (
        <form
          className="acct-form"
          onSubmit={(e) => {
            e.preventDefault()
            remove.mutate(
              { email: typed, ...(has ? { password } : {}) },
              { onSuccess: onDeleted },
            )
          }}
        >
          <input
            type="email"
            placeholder={`Type ${email} to confirm`}
            aria-label="Your account's email"
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
            required
          />
          {has ? (
            <input
              type="password"
              autoComplete="current-password"
              placeholder="Your password"
              aria-label="Your password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          ) : null}
          {remove.error ? (
            <small className="acct-error">{messageOf(remove.error) ?? 'That did not work.'}</small>
          ) : null}
          <span className="acct-form-actions">
            <button type="button" className="btn sm quiet" onClick={() => setOpen(false)}>
              Keep my account
            </button>
            <button
              type="submit"
              className="btn sm acct-danger"
              disabled={!matches || (has && !password) || remove.isPending}
            >
              {remove.isPending ? 'Deleting…' : 'Delete forever'}
            </button>
          </span>
        </form>
      ) : (
        <span className="acct-row-end">
          <button type="button" className="btn sm quiet" data-bad onClick={() => setOpen(true)}>
            Delete…
          </button>
        </span>
      )}
    </div>
  )
}

/** For the team (`LUMINA_ADMIN_EMAILS`): give an account credits while payments are not in. */
function GiveCredits() {
  const account = useAccount()
  const give = useGiveCredits()
  const session = useSession().data
  const [email, setEmail] = useState('')
  const [amount, setAmount] = useState('1000')
  const [reason, setReason] = useState('')
  if (!account.data?.is_admin) return null
  const n = Number(amount)
  return (
    <section className="card acct-card acct-admin" aria-label="Give credits">
      <div className="acct-admin-head">
        <span className="chip acct-chip">Admin</span>
        <b>Give credits</b>
        <small>One credit is one US cent. It shows in their history with your reason.</small>
      </div>
      <form
        className="acct-admin-form"
        onSubmit={(e) => {
          e.preventDefault()
          give.mutate({ email: email || session?.email || '', amount: n, reason: reason || 'grant' })
        }}
      >
        <input
          type="email"
          placeholder={session?.email ? `Their email · empty gives to you` : 'Their email'}
          aria-label="Their email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <input
          type="number"
          min={1}
          max={1000000}
          step={1}
          aria-label="Credits"
          value={amount}
          onChange={(e) => setAmount(e.target.value)}
          required
        />
        <input
          placeholder="Reason · e.g. beta tester"
          aria-label="Reason"
          maxLength={80}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
        <button
          type="submit"
          className="btn sm primary"
          disabled={give.isPending || !(n > 0)}
        >
          {give.isPending ? 'Giving…' : `Give ${n > 0 ? n.toLocaleString() : ''} credits`}
        </button>
      </form>
      {give.data ? (
        <small className="acct-admin-done">
          Gave {n.toLocaleString()} credits to {give.data.email} — their balance is now{' '}
          {give.data.balance.toLocaleString()}.
        </small>
      ) : null}
      {give.error ? (
        <small className="acct-error">{messageOf(give.error) ?? 'That did not work.'}</small>
      ) : null}
    </section>
  )
}

