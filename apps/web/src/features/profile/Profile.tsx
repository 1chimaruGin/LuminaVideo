/**
 * Profile: who you are and your credits up top, a short list on the left that follows your
 * reading, and one quiet card per section (`research/ui/app/profile.*`).
 *
 * Credits are a section here, not a screen of their own: the credits pill opens this page at
 * "Plan & credits". What has no backend yet — payments, connected channels, notifications,
 * a second Studio language — is drawn switched off, with the reason, so the page does not
 * change shape when it arrives.
 */
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'

import { useQueryClient } from '@tanstack/react-query'

import type { PricesOut, TariffOut } from '@lumina/client'

import { downloadMyData } from '../../api/client'
import { uploadFile } from '../../api/upload'
import { messageOf } from '../../api/errors'
import {
  useAccount,
  useChangePassword,
  useDeleteAccount,
  useDeleteVoice,
  useEditAccount,
  useGiveCredits,
  useHistory,
  useLinkProvider,
  useMonth,
  useMyVoice,
  usePacks,
  usePay,
  usePayments,
  useSeriesPrices,
  useSession,
  useTariff,
  useUnlinkProvider,
} from '../../api/queries'
import type { Studio } from '../../app/live'
import {
  MarkApple,
  MarkGitHub,
  MarkGoogle,
  MarkInstagram,
  MarkTelegram,
  MarkTikTok,
  MarkYouTube,
} from '../../app/brand-icons'
import { TelegramWait } from '../auth/Telegram'
import { AvatarFace } from '../../ui/Avatar'
import { Skeleton } from '../../ui/Img'
import {
  IconBell,
  IconCamera,
  IconCoin,
  IconLink,
  IconLock,
  IconOut,
  IconUpload,
  IconUser,
} from '../../ui/icons'
import { squareAvatar } from './avatar'
import { byDay, monthStart, signed } from './spending'
import './profile.css'

/** The server's support address (`lumina.api.failures.SUPPORT`). */
const SUPPORT = 'support@lumina-video.app'
/** The marketing site, where the Privacy policy and the Terms live. */
const SITE = 'https://lumina-video.app'

const SECTIONS = [
  { id: 'account', name: 'Account', icon: IconUser },
  { id: 'credits', name: 'Plan & credits', icon: IconCoin },
  { id: 'connected', name: 'Connected accounts', icon: IconLink },
  { id: 'notify', name: 'Notifications', icon: IconBell },
  { id: 'privacy', name: 'Privacy & data', icon: IconLock },
] as const
type Section = (typeof SECTIONS)[number]['id']

/** Up to two initials, from the name's first and last words. */
export function initials(name: string): string {
  const firsts = name
    .split(/\s+/)
    .filter(Boolean)
    .map((w) => [...w][0] ?? '')
  if (!firsts.length) return '?'
  return [firsts[0], firsts.length > 1 ? firsts.at(-1) : ''].join('').toUpperCase()
}

export function Profile({ s }: { s: Studio }) {
  const session = useSession().data
  const email = session?.email ?? ''
  const name = session?.display_name?.trim() || s.channel?.name?.trim() || email.split('@')[0] || ''
  const [current, setCurrent] = useState<Section>(s.screen === 'credits' ? 'credits' : 'account')
  const body = useRef<HTMLDivElement>(null)
  const photo = usePhoto()
  const picture = session?.avatar_asset_id ?? null

  const go = (id: Section, smooth = true) => {
    setCurrent(id)
    const el = body.current?.querySelector<HTMLElement>(`#pf-${id}`)
    el?.scrollIntoView({ behavior: smooth ? 'smooth' : 'auto', block: 'start' })
  }

  //: Opened from the credits pill: straight to the credits, without a slide down the page.
  useEffect(() => {
    //: After the frame has put the new screen at its top.
    if (s.screen === 'credits') requestAnimationFrame(() => go('credits', false))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [s.screen])

  //: The list on the left follows the section being read.
  useEffect(() => {
    const cards = SECTIONS.map((x) => body.current?.querySelector<HTMLElement>(`#pf-${x.id}`))
    const seen = new IntersectionObserver(
      (entries) => {
        const top = entries
          .filter((e) => e.isIntersecting)
          .sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)[0]
        if (top) setCurrent(top.target.id.slice(3) as Section)
      },
      { rootMargin: '-15% 0px -70% 0px' },
    )
    cards.forEach((c) => c && seen.observe(c))
    return () => seen.disconnect()
  }, [])

  return (
    <div className="pf">
      {photo.field}
      <div className="pf-head">
        <button
          type="button"
          className="pf-av"
          aria-busy={photo.busy || undefined}
          aria-label={picture ? 'Change your photo' : 'Add a photo'}
          title={picture ? 'Change your photo' : 'Add a photo'}
          disabled={photo.busy}
          onClick={photo.choose}
        >
          <AvatarFace picture={picture} initials={initials(name)} />
          <span className="pf-av-cam" aria-hidden="true">
            <IconCamera />
          </span>
        </button>
        <div className="pf-who">
          <span className="pf-eyebrow">Profile</span>
          <h1>{name || 'Your account'}</h1>
          <p>
            {email ? <span className="pf-email">{email}</span> : null}
            <span className="pf-plan-tag">Beta plan</span>
          </p>
        </div>
        <div className="pf-bal">
          <small>Credits</small>
          <b>{s.balanceKnown ? s.balance.toLocaleString() : '—'}</b>
          <button type="button" className="ui-go" onClick={() => go('credits')}>
            Buy credits
          </button>
        </div>
      </div>

      <div className="pf-layout">
        <nav className="pf-nav" aria-label="Profile sections">
          {SECTIONS.map(({ id, name: label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              aria-current={current === id || undefined}
              onClick={() => go(id)}
            >
              <Icon />
              <span>{label}</span>
            </button>
          ))}
          <button type="button" className="pf-out" onClick={s.signOut}>
            <IconOut />
            <span>Sign out</span>
          </button>
        </nav>

        <div className="pf-body" ref={body}>
          <Card id="account" title="Account">
            <NameRow name={name} />
            <PhotoRow photo={photo} picture={picture} initials={initials(name)} />
            <Row label="Email">{email || <span className="pf-mute">None yet</span>}</Row>
            <SignedInWith />
            <PasswordRow />
            <Row label="Studio language" end={<span className="ui-soon">More soon</span>}>
              English
            </Row>
          </Card>

          <Card
            id="credits"
            title="Plan & credits"
            sub="Every tool takes credits as it works. You only pay for what you make, and a failed step is refunded."
          >
            <Credits balance={s.balanceKnown ? s.balance : null} onChanged={() => s.buy(0)} />
          </Card>

          <Card
            id="connected"
            title="Connected accounts"
            sub="Hear about new features on Telegram, and soon post finished videos to your channels."
          >
            <TelegramRow />
            {(
              [
                ['TikTok', <MarkTikTok size={17} key="t" />],
                ['YouTube', <MarkYouTube size={17} key="y" />],
                ['Instagram', <MarkInstagram size={17} key="i" />],
              ] as const
            ).map(([n, mark]) => (
              <Row
                key={n}
                label={
                  <span className="pf-sn">
                    <span className="pf-ic">{mark}</span>
                    {n}
                  </span>
                }
                end={<span className="ui-soon">Soon</span>}
              >
                <span className="pf-mute">Not connected</span>
              </Row>
            ))}
          </Card>

          <Card
            id="notify"
            title="Notifications"
            sub="Needs an email service, which is not connected yet."
          >
            <div className="pf-togs">
              <Toggle
                b="A video is ready"
                small="When an export finishes, so you can close the tab"
              />
              <Toggle b="Something needs you" small="A script or a word check waits for you" />
              <Toggle b="Credits running low" small="When fewer than 200 are left" />
            </div>
          </Card>

          <Card id="privacy" title="Privacy & data">
            <VoiceRow />
            <Row
              label="Privacy and terms"
              end={
                <a className="ui-chip" href={`${SITE}/privacy`} target="_blank" rel="noreferrer">
                  Read
                </a>
              }
            >
              <span className="pf-mute">What we keep, and why</span>
            </Row>
            <Row
              label="Help"
              end={
                <a className="ui-chip" href={`mailto:${SUPPORT}`}>
                  Write to us
                </a>
              }
            >
              <span className="pf-mute">{SUPPORT}</span>
            </Row>
            <DownloadRow />
            <DeleteBox email={email} onDeleted={s.signOut} />
          </Card>
        </div>
      </div>
    </div>
  )
}

function Card({
  id,
  title,
  sub,
  children,
}: {
  id: Section
  title: string
  sub?: string
  children: ReactNode
}) {
  return (
    <section className="pf-card" id={`pf-${id}`} aria-labelledby={`pf-${id}-h`}>
      <header>
        <h2 id={`pf-${id}-h`}>{title}</h2>
        {sub ? <small>{sub}</small> : null}
      </header>
      {children}
    </section>
  )
}

/** Label left, value in the middle, the action right — the same on every row. */
function Row({
  label,
  children,
  end,
  note,
}: {
  label: ReactNode
  children?: ReactNode
  end?: ReactNode
  /** A line under the value: what just happened, or what went wrong. */
  note?: ReactNode
}) {
  return (
    <div className="pf-row">
      <span className="pf-l">{label}</span>
      <span className="pf-v">
        {children}
        {note ? <small className="pf-note">{note}</small> : null}
      </span>
      <span className="pf-end">{end}</span>
    </div>
  )
}

/** A switch for something that cannot be sent yet: off, and not pressable. */
function Toggle({ b, small }: { b: string; small: string }) {
  return (
    <label className="pf-tog" aria-disabled="true">
      <span>
        <b>{b}</b>
        <small>{small}</small>
      </span>
      <input type="checkbox" disabled checked={false} readOnly />
      <i aria-hidden="true" />
    </label>
  )
}

/* ------------------------------------------------------------- account */

const PROVIDER_NAMES: Record<string, string> = {
  google: 'Google',
  github: 'GitHub',
  apple: 'Apple',
  telegram: 'Telegram',
}
const named = (id: string) => PROVIDER_NAMES[id] ?? id
const MARKS: Record<string, (p: { size?: number }) => ReactNode> = {
  google: MarkGoogle,
  github: MarkGitHub,
  apple: MarkApple,
  telegram: MarkTelegram,
}
/** The provider's own mark, at the size of a chip's text. */
function MarkOf({ id }: { id: string }) {
  const Mark = MARKS[id]
  return Mark ? <Mark size={15} /> : null
}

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
    <Row
      label="Sign in"
      note={
        error ? <span className="pf-bad">{messageOf(error) ?? 'That did not work.'}</span> : outcome
      }
      end={
        a?.linkable.some((p) => p.id !== 'telegram') ? (
          <span className="pf-acts">
            {a.linkable
              .filter((p) => p.id !== 'telegram')
              .map((p) => (
                <button
                  key={p.id}
                  type="button"
                  className="ui-chip pf-brand"
                  disabled={link.isPending}
                  onClick={() => link.mutate(p.id)}
                >
                  <MarkOf id={p.id} />
                  Add {p.name}
                </button>
              ))}
          </span>
        ) : null
      }
    >
      {!a ? (
        <Skeleton className="pf-skel" />
      ) : (
        <span className="pf-chips">
          {a.has_password ? <span className="pf-tag">Email and password</span> : null}
          {a.linked.map((l) => (
            <span key={l.provider} className="pf-tag">
              <MarkOf id={l.provider} />
              {named(l.provider)}
              {/* Telegram is connected and taken off under Connected accounts, not here too. */}
              {ways > 1 && l.provider !== 'telegram' ? (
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
        </span>
      )}
    </Row>
  )
}

/**
 * Telegram: where Lumina's news reaches you, and one more way to sign in.
 *
 * Connected by the same "open Telegram, press Yes" as signing in. Soon, not a dead button,
 * while this server has no bot.
 */
function TelegramRow() {
  const account = useAccount()
  const unlink = useUnlinkProvider()
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [joined, setJoined] = useState(false)
  const a = account.data
  const on = a?.linked.some((l) => l.provider === 'telegram') ?? false
  const can = a?.linkable.some((p) => p.id === 'telegram') ?? false
  //: The only way into the account (made with Telegram): it cannot be taken off.
  const only = !!a && on && !a.has_password && a.linked.length === 1
  const label = (
    <span className="pf-sn">
      <span className="pf-ic">
        <MarkTelegram size={17} />
      </span>
      Telegram
    </span>
  )
  if (open) {
    return (
      <div className="pf-tg">
        <TelegramWait
          join
          onDone={() => {
            setOpen(false)
            setJoined(true)
            void qc.invalidateQueries({ queryKey: ['account'] })
          }}
          onCancel={() => setOpen(false)}
        />
      </div>
    )
  }
  return (
    <Row
      label={label}
      note={
        unlink.error ? (
          <span className="pf-bad">{messageOf(unlink.error) ?? 'That did not work.'}</span>
        ) : joined && on ? (
          'News of new features will come there, and you can sign in with it.'
        ) : null
      }
      end={
        !a || only ? null : on ? (
          <button
            type="button"
            className="ui-chip"
            disabled={unlink.isPending}
            onClick={() => {
              setJoined(false)
              unlink.mutate('telegram')
            }}
          >
            Disconnect
          </button>
        ) : can ? (
          <button
            type="button"
            className="ui-chip pf-brand"
            onClick={() => {
              unlink.reset()
              setOpen(true)
            }}
          >
            Connect
          </button>
        ) : (
          <span className="ui-soon">Soon</span>
        )
      }
    >
      {!a ? (
        <Skeleton className="pf-skel" />
      ) : on ? (
        <span>Connected</span>
      ) : (
        <span className="pf-mute">News of new features and offers</span>
      )}
    </Row>
  )
}

/** The name the Studio greets you by, shown on Home and in the top bar. */
function NameRow({ name }: { name: string }) {
  const edit = useEditAccount()
  const [open, setOpen] = useState(false)
  const [value, setValue] = useState(name)
  const typed = value.trim()
  if (open) {
    return (
      <form
        className="pf-row pf-form"
        onSubmit={(e) => {
          e.preventDefault()
          edit.mutate({ display_name: typed }, { onSuccess: () => setOpen(false) })
        }}
      >
        <span className="pf-l">Name</span>
        <span className="pf-v pf-fields">
          <input
            autoFocus
            autoComplete="name"
            aria-label="Your name"
            maxLength={60}
            value={value}
            onChange={(e) => setValue(e.target.value)}
            onKeyDown={(e) => e.key === 'Escape' && setOpen(false)}
            required
          />
          {edit.error ? (
            <small className="pf-note pf-bad">
              {messageOf(edit.error) ?? 'That did not work.'}
            </small>
          ) : null}
        </span>
        <span className="pf-end pf-acts">
          <button type="button" className="ui-chip" onClick={() => setOpen(false)}>
            Cancel
          </button>
          <button
            type="submit"
            className="ui-go pf-sm"
            disabled={edit.isPending || !typed || typed === name}
          >
            {edit.isPending ? 'Saving…' : 'Save'}
          </button>
        </span>
      </form>
    )
  }
  return (
    <Row
      label="Name"
      end={
        <button
          type="button"
          className="ui-chip"
          onClick={() => {
            edit.reset()
            setValue(name)
            setOpen(true)
          }}
        >
          Rename
        </button>
      }
    >
      {name || '—'}
    </Row>
  )
}

type Photo = ReturnType<typeof usePhoto>

/**
 * Choosing a photo: the browser crops it square and small, it uploads, and the account points
 * at it. One for the page, so the round avatar up top and the Photo row are the same control.
 */
function usePhoto() {
  const edit = useEditAccount()
  const input = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const take = async (file: File) => {
    setBusy(true)
    setError(null)
    try {
      const square = await squareAvatar(file)
      const sent = await uploadFile(square)
      await edit.mutateAsync({ avatar_asset_id: sent.asset_id })
    } catch (e) {
      setError(messageOf(e, 'That photo did not upload. Try again.'))
    } finally {
      setBusy(false)
    }
  }
  return {
    busy: busy || edit.isPending,
    error,
    choose: () => input.current?.click(),
    remove: () => {
      setError(null)
      edit.mutate(
        { avatar_asset_id: null },
        { onError: (e) => setError(messageOf(e, 'That did not work.')) },
      )
    },
    field: (
      <input
        ref={input}
        type="file"
        accept="image/jpeg,image/png,image/webp,image/gif"
        hidden
        onChange={(e) => {
          const file = e.target.files?.[0]
          //: Cleared, so choosing the same file again still counts as a choice.
          e.target.value = ''
          if (file) void take(file)
        }}
      />
    ),
  }
}

function PhotoRow({
  photo,
  picture,
  initials: letters,
}: {
  photo: Photo
  picture: string | null
  initials: string
}) {
  return (
    <Row
      label="Photo"
      note={photo.error ? <span className="pf-bad">{photo.error}</span> : null}
      end={
        <span className="pf-acts">
          {picture ? (
            <button type="button" className="ui-chip" disabled={photo.busy} onClick={photo.remove}>
              Remove
            </button>
          ) : null}
          <button type="button" className="ui-chip" disabled={photo.busy} onClick={photo.choose}>
            {photo.busy ? 'Saving…' : picture ? 'Change' : 'Upload'}
          </button>
        </span>
      }
    >
      <span className="pf-photo">
        <span className="pf-photo-face" aria-hidden="true">
          <AvatarFace picture={picture} initials={letters} />
        </span>
        <span className="pf-mute">
          {picture
            ? 'Shown on your profile and in the top bar'
            : 'Your initials, until you add one'}
        </span>
      </span>
    </Row>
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
  //: Made with Telegram: a password signs in with an email, and there is none yet.
  const noEmail = account.data ? account.data.email == null : false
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
  if (open) {
    return (
      <form className="pf-row pf-form" onSubmit={submit}>
        <span className="pf-l">Password</span>
        <span className="pf-v pf-fields">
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
            <small className="pf-note pf-bad">
              {messageOf(change.error) ?? 'That did not work.'}
            </small>
          ) : null}
        </span>
        <span className="pf-end pf-acts">
          <button type="button" className="ui-chip" onClick={() => setOpen(false)}>
            Cancel
          </button>
          <button
            type="submit"
            className="ui-go pf-sm"
            disabled={change.isPending || next.length < 8}
          >
            {change.isPending ? 'Saving…' : 'Save'}
          </button>
        </span>
      </form>
    )
  }
  if (noEmail && !has) {
    return (
      <Row
        label="Password"
        note="Add Google or GitHub under Sign in first, so the account has an email."
      >
        <span className="pf-mute">None yet</span>
      </Row>
    )
  }
  return (
    <Row
      label="Password"
      note={done ? 'Changed. Use the new one next time you sign in.' : null}
      end={
        <button
          type="button"
          className="ui-chip"
          onClick={() => {
            setDone(false)
            setOpen(true)
          }}
        >
          {has ? 'Change' : 'Set a password'}
        </button>
      }
    >
      {has ? (
        <span className="pf-dots">••••••••••</span>
      ) : (
        <span className="pf-mute">None yet</span>
      )}
    </Row>
  )
}

/* ------------------------------------------------------------- credits */

type PriceRow = [what: string, price: string]

/** The price list in the words a creator uses, by what they make — from the server's numbers. */
function priceGroups(t: TariffOut | undefined, s: PricesOut | undefined): [string, PriceRow[]][] {
  const groups: [string, PriceRow[]][] = []
  if (s) {
    const engines = s.engines?.length
      ? s.engines.map((e) => `${e.name} ${e.per_s}`).join(' · ')
      : `${s.animate_per_s}`
    groups.push([
      'Create',
      [
        ['Research · the facts looked up', `${s.research}`],
        ['Script', `${s.write}`],
        ['Storyboard · every picture, checked', `${s.board}`],
        ['A picture drawn again', `${s.redraw}`],
        ['Animation, a second', engines],
        ['Final video · voices, music, subtitles', `${s.finish}`],
        ['Each further language', `${s.language}`],
        ['Reading a sample video', `${s.study}`],
        ['Cast sheets for a show', `${s.cast}`],
      ],
    ])
  }
  if (t) {
    groups.push([
      'Your videos',
      [
        [`First ${t.included_minutes} minutes of every video`, 'Included'],
        ['Listening, a minute after that', `${t.listen_per_minute}`],
        ['Each extra caption language, a minute', `${t.translate_per_minute}`],
        ['Voice, a minute · Standard', `${t.voice_standard_per_minute}`],
        ['Voice, a minute · Premium', `${t.voice_premium_per_minute}`],
        ['Export, each shape', `${t.export_minimum} + ${t.export_per_minute} a minute`],
        ['Clip · finding the moments', `${t.find_moments}`],
        ['Narrate · writing the script', `${t.write_script}`],
        ['Recap · writing it, a minute', `${t.recap_per_minute}`],
        ['A scene drawn', `${t.draft}`],
      ],
    ])
  }
  return groups
}

/** Days shown before "Show all": enough to see this week's work. */
const SHOWN_ROWS = 10

function Credits({ balance, onChanged }: { balance: number | null; onChanged: () => void }) {
  const history = useHistory()
  const tariff = useTariff()
  const series = useSeriesPrices()
  const [since] = useState(monthStart)
  const month = useMonth(since)
  const account = useAccount()
  const [all, setAll] = useState(false)
  const [costs, setCosts] = useState(false)
  const days = byDay(history.data ?? [])
  const count = days.reduce((n, d) => n + d.rows.length, 0)
  //: The newest SHOWN_ROWS rows, still under their days' headings.
  let left = all ? Infinity : SHOWN_ROWS
  const shown = days
    .map((d) => {
      const rows = d.rows.slice(0, Math.max(0, left))
      left -= rows.length
      return { ...d, rows }
    })
    .filter((d) => d.rows.length)
  const groups = priceGroups(tariff.data, series.data)
  return (
    <>
      <div className="pf-plan">
        <span>
          <small>Credits left</small>
          <b className="pf-gold">{balance === null ? '—' : balance.toLocaleString()}</b>
        </span>
        <span>
          <small>Used this month</small>
          <b>{month.data ? month.data.used.toLocaleString() : '—'}</b>
        </span>
        <span>
          <small>Received this month</small>
          <b>{month.data ? month.data.received.toLocaleString() : '—'}</b>
        </span>
      </div>

      <Buy />

      {groups.length ? (
        <div className="pf-costs">
          <button
            type="button"
            className="pf-toggle"
            aria-expanded={costs}
            onClick={() => setCosts((c) => !c)}
          >
            <span>
              <b>What things cost</b>
              <small>In credits. One credit is one US cent.</small>
            </span>
          </button>
          {costs ? (
            <div className="pf-price-groups">
              {groups.map(([title, rows]) => (
                <div key={title}>
                  <h4 className="pf-sub3">{title}</h4>
                  <div className="pf-hist">
                    {rows.map(([what, n]) => (
                      <div className="pf-h pf-h-2" key={what}>
                        <span>{what}</span>
                        <b>{n}</b>
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}

      <h3 className="pf-sub3 pf-hist-head">History</h3>
      {history.isLoading ? (
        <div className="pf-hist">
          <Skeleton className="pf-skel-row" />
          <Skeleton className="pf-skel-row" />
          <Skeleton className="pf-skel-row" />
        </div>
      ) : !count ? (
        <p className="pf-mute pf-empty">Nothing yet. What you spend and get back shows here.</p>
      ) : (
        <div className="pf-days">
          {shown.map((day) => (
            <section className="pf-day" key={day.key} aria-label={day.label}>
              <header>
                <span>{day.label}</span>
                <small>{signed(day.total)}</small>
              </header>
              {day.rows.map(({ e, d }) => (
                <div className="pf-h pf-h-2" key={e.id}>
                  <span className="pf-what">
                    <span>{d.what}</span>
                    {d.about ? <small>{d.about}</small> : null}
                  </span>
                  <b className={d.delta > 0 ? 'pf-plus' : undefined}>{signed(d.delta)}</b>
                </div>
              ))}
            </section>
          ))}
          {count > SHOWN_ROWS ? (
            <button type="button" className="pf-more pf-more-sm" onClick={() => setAll((a) => !a)}>
              {all ? 'Show fewer' : `Show all ${count}`}
            </button>
          ) : null}
        </div>
      )}

      {account.data?.is_admin ? <GiveCredits onGiven={onChanged} /> : null}
    </>
  )
}

/** "1,000 credits" / "45,000 Ks". */
const ks = (n: number) => `${n.toLocaleString('en')} Ks`

/**
 * Buying credits by KBZPay, confirmed by hand (#35): pick a pack, pay our account by its QR or
 * phone number, then send the receipt and its transaction number. The team checks it in
 * Telegram; the credits arrive when it is confirmed, and a rejection says why.
 */
function Buy() {
  const packs = usePacks()
  const payments = usePayments()
  const pay = usePay()
  const [pack, setPack] = useState('small')
  const [file, setFile] = useState<File | null>(null)
  const [sending, setSending] = useState(false)
  const [failed, setFailed] = useState<unknown>(null)
  const [copied, setCopied] = useState(false)
  const kbz = packs.data?.kbzpay
  const list = packs.data?.packs ?? []
  const chosen = list.find((p) => p.id === pack) ?? list[0]
  //: What the smallest pack would cost for as many credits: the saving a bigger one shows.
  const each = list[0] ? list[0].kyat / list[0].credits : 0
  if (!packs.data) return null
  if (!kbz || !chosen)
    return (
      <div className="pf-buy">
        <span>
          <b>
            Buy credits <span className="ui-soon">Soon</span>
          </b>
          <small>
            Payments open soon, by KBZPay. Need credits now? Write to{' '}
            <a href={`mailto:${SUPPORT}`}>{SUPPORT}</a>.
          </small>
        </span>
      </div>
    )
  const send = async () => {
    if (!file || sending) return
    setSending(true)
    setFailed(null)
    try {
      const up = await uploadFile(file)
      await pay.mutateAsync({ pack: chosen.id as 'small', receipt_asset_id: up.asset_id })
      setFile(null)
    } catch (e) {
      setFailed(e)
    } finally {
      setSending(false)
    }
  }
  const copy = () =>
    void navigator.clipboard
      ?.writeText(kbz.phone)
      .then(() => setCopied(true))
      .catch(() => {})
  return (
    <section className="pf-pay" aria-label="Buy credits">
      <h3 className="pf-sub3">Buy credits</h3>
      <div className="pf-packs" role="radiogroup" aria-label="Pack">
        {list.map((p) => {
          const saved = Math.round(p.credits * each - p.kyat)
          return (
            <button
              key={p.id}
              type="button"
              role="radio"
              aria-checked={p.id === chosen.id}
              onClick={() => setPack(p.id)}
            >
              <b>{p.credits.toLocaleString('en')} credits</b>
              <span>{ks(p.kyat)}</span>
              <small>{saved > 0 ? `Save ${ks(saved)}` : 'Starter'}</small>
            </button>
          )
        })}
      </div>

      <div className="pf-pay-grid">
        <div className="pf-qr">
          <img src={kbz.qr_url} alt="KBZPay QR to pay Lumina" />
        </div>
        <div className="pf-pay-steps">
          <ol>
            <li>
              <b>Pay {ks(chosen.kyat)} with KBZPay</b>
              <small>Scan the QR, or pay this number. Pay the exact amount.</small>
              <span className="pf-kbz">
                <span>
                  <small>Phone</small>
                  <b>{kbz.phone}</b>
                </span>
                <span>
                  <small>Name</small>
                  <b>{kbz.name}</b>
                </span>
                <button type="button" className="ui-chip pf-sm" onClick={copy}>
                  {copied ? 'Copied' : 'Copy number'}
                </button>
              </span>
            </li>
            <li>
              <b>Send the receipt</b>
              <small>A screenshot of the payment in KBZPay.</small>
              <ReceiptPick file={file} onFile={setFile} disabled={sending} />
              {file ? (
                <button
                  type="button"
                  className="ui-go pf-send"
                  disabled={sending}
                  onClick={() => void send()}
                >
                  {sending ? 'Sending…' : 'Send receipt'}
                </button>
              ) : null}
              {failed ? (
                <small className="pf-note pf-bad">
                  {messageOf(failed) ?? 'That did not send. Try again.'}
                </small>
              ) : pay.isSuccess ? (
                <small className="pf-note">
                  Sent. The team checks it soon, and your credits arrive when it is confirmed.
                </small>
              ) : null}
            </li>
          </ol>
        </div>
      </div>

      {payments.data?.length ? (
        <div className="pf-hist pf-paid">
          {payments.data.map((p) => (
            <div className="pf-h pf-h-2" key={p.id}>
              <span className="pf-what">
                <span>
                  {p.credits.toLocaleString('en')} credits · {ks(p.kyat)}
                </span>
                <small>
                  {p.state === 'rejected' && p.reason
                    ? p.reason
                    : `Sent ${new Date(p.created_at).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })} · payment ${p.code}`}
                </small>
              </span>
              <b className={`pf-state pf-state-${p.state}`}>
                {p.state === 'waiting'
                  ? 'Being checked'
                  : p.state === 'confirmed'
                    ? 'Added'
                    : 'Rejected'}
              </b>
            </div>
          ))}
        </div>
      ) : null}
    </section>
  )
}

/**
 * The receipt's screenshot: a large box to press (or drop the picture on) until one is chosen,
 * then the picture itself, with Change and Remove.
 */
function ReceiptPick({
  file,
  onFile,
  disabled,
}: {
  file: File | null
  onFile: (f: File | null) => void
  disabled: boolean
}) {
  const [over, setOver] = useState(false)
  const [preview, setPreview] = useState<string | null>(null)
  useEffect(() => {
    if (!file) return setPreview(null)
    const url = URL.createObjectURL(file)
    setPreview(url)
    return () => URL.revokeObjectURL(url)
  }, [file])
  const take = (f: File | undefined | null) => {
    if (f && f.type.startsWith('image/')) onFile(f)
  }
  const input = (
    <input
      type="file"
      accept="image/*"
      disabled={disabled}
      onChange={(e) => {
        take(e.target.files?.[0])
        e.target.value = ''
      }}
    />
  )
  if (file)
    return (
      <div className="pf-picked">
        {preview ? <img src={preview} alt="Your receipt" /> : <span className="pf-thumb" />}
        <span className="pf-picked-name">
          <b>{file.name}</b>
          <small>Receipt ready to send</small>
        </span>
        <span className="pf-acts">
          <label className="ui-chip pf-sm pf-change">
            {input}
            Change
          </label>
          <button
            type="button"
            className="ui-chip pf-sm"
            disabled={disabled}
            onClick={() => onFile(null)}
          >
            Remove
          </button>
        </span>
      </div>
    )
  return (
    <label
      className="pf-drop"
      data-over={over || undefined}
      onDragOver={(e) => {
        e.preventDefault()
        setOver(true)
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault()
        setOver(false)
        take(e.dataTransfer.files?.[0])
      }}
    >
      {input}
      <span className="pf-drop-ico" aria-hidden="true">
        <IconUpload />
      </span>
      <span>
        <b>Upload receipt</b>
        <small>Choose the KBZPay screenshot, or drop it here</small>
      </span>
    </label>
  )
}

/** For the team (`LUMINA_ADMIN_EMAILS`): give an account credits while payments are not in. */
function GiveCredits({ onGiven }: { onGiven: () => void }) {
  const give = useGiveCredits()
  const session = useSession().data
  const [email, setEmail] = useState('')
  const [amount, setAmount] = useState('1000')
  const [reason, setReason] = useState('')
  const n = Number(amount)
  return (
    <div className="pf-admin">
      <b>
        Give credits <span className="pf-tag">Team only</span>
      </b>
      <small>One credit is one US cent. It shows in their history with your reason.</small>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          give.mutate(
            { email: email || session?.email || '', amount: n, reason: reason || 'grant' },
            { onSuccess: onGiven },
          )
        }}
      >
        <input
          type="email"
          placeholder="Their email · empty gives to you"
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
        <button type="submit" className="ui-go pf-sm" disabled={give.isPending || !(n > 0)}>
          {give.isPending ? 'Giving…' : `Give ${n > 0 ? n.toLocaleString() : ''}`}
        </button>
      </form>
      {give.data ? (
        <small className="pf-note">
          Gave {n.toLocaleString()} credits to {give.data.email} — their balance is now{' '}
          {give.data.balance.toLocaleString()}.
        </small>
      ) : null}
      {give.error ? (
        <small className="pf-note pf-bad">{messageOf(give.error) ?? 'That did not work.'}</small>
      ) : null}
    </div>
  )
}

/* ------------------------------------------------------------- privacy */

/** The cloned voice, if there is one: only this account can use it, and it can go any time. */
function VoiceRow() {
  const mine = useMyVoice()
  const remove = useDeleteVoice()
  const [asking, setAsking] = useState(false)
  if (!mine.data) {
    return (
      <Row label="Your voice">
        <span className="pf-mute">No cloned voice</span>
      </Row>
    )
  }
  return (
    <Row
      label="Your voice"
      note={
        remove.isError ? (
          <span className="pf-bad">
            {messageOf(remove.error, 'It could not be deleted. Try again.')}
          </span>
        ) : null
      }
      end={
        asking ? (
          <span className="pf-acts">
            <button type="button" className="ui-chip" onClick={() => setAsking(false)}>
              Keep
            </button>
            <button
              type="button"
              className="pf-del"
              disabled={remove.isPending}
              onClick={() => remove.mutate(undefined, { onSettled: () => setAsking(false) })}
            >
              {remove.isPending ? 'Deleting…' : 'Delete for good'}
            </button>
          </span>
        ) : (
          <button type="button" className="ui-chip" onClick={() => setAsking(true)}>
            Delete voice
          </button>
        )
      }
    >
      {mine.data.name} · only you can use it
    </Row>
  )
}

/** Everything the account holds, as one file — fetched with the session, saved by the browser. */
function DownloadRow() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  return (
    <Row
      label="Your data"
      note={error ? <span className="pf-bad">{error}</span> : null}
      end={
        <button
          type="button"
          className="ui-chip"
          disabled={busy}
          onClick={() => {
            setBusy(true)
            setError(null)
            downloadMyData()
              .catch((e: unknown) =>
                setError(e instanceof Error ? e.message : 'That did not work.'),
              )
              .finally(() => setBusy(false))
          }}
        >
          {busy ? 'Gathering…' : 'Download'}
        </button>
      }
    >
      <span className="pf-mute">Your videos’ words, settings and credit history, as one file</span>
    </Row>
  )
}

/**
 * Leaving. Typed, not clicked: the account's email, and its password when it has one — so a
 * tap in the wrong place cannot do it.
 */
function DeleteBox({ email, onDeleted }: { email: string; onDeleted: () => void }) {
  const account = useAccount()
  const remove = useDeleteAccount()
  const [open, setOpen] = useState(false)
  const [typed, setTyped] = useState('')
  const [password, setPassword] = useState('')
  const has = account.data?.has_password ?? true
  //: An account made with Telegram has no email: the word "delete" instead.
  const word = email || 'delete'
  const matches = typed.trim().toLowerCase() === word.toLowerCase()
  return (
    <div className="pf-danger">
      <span>
        <b>Delete account</b>
        <small>
          Removes your videos, their files, your voice and your credits. This can’t be undone.
        </small>
      </span>
      {open ? (
        <form
          className="pf-danger-form"
          onSubmit={(e) => {
            e.preventDefault()
            remove.mutate({ email: typed, ...(has ? { password } : {}) }, { onSuccess: onDeleted })
          }}
        >
          <input
            type={email ? 'email' : 'text'}
            placeholder={`Type ${word} to confirm`}
            aria-label={email ? "Your account's email" : 'The word delete'}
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
            <small className="pf-bad">{messageOf(remove.error) ?? 'That did not work.'}</small>
          ) : null}
          <span className="pf-acts">
            <button type="button" className="ui-chip" onClick={() => setOpen(false)}>
              Keep my account
            </button>
            <button
              type="submit"
              className="pf-del"
              disabled={!matches || (has && !password) || remove.isPending}
            >
              {remove.isPending ? 'Deleting…' : 'Delete forever'}
            </button>
          </span>
        </form>
      ) : (
        <button type="button" className="pf-del" onClick={() => setOpen(true)}>
          Delete account
        </button>
      )}
    </div>
  )
}
