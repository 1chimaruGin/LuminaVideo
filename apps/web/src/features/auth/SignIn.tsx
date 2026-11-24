/**
 * Sign in, and make an account.
 *
 * The first screen anyone sees, so it introduces the product as well as letting them in: real
 * episodes made with Lumina play beside the form, one at a time, on a wide screen. On a phone,
 * or a light connection, they stay away or stay still — the form is what matters there.
 *
 * One card, two modes. The difference between them is a heading and a name field, so the
 * switch sits on the card rather than sending anyone to another page.
 */
import { useEffect, useRef, useState } from 'react'

import { API_BASE, setToken } from '../../api/client'
import { messageOf } from '../../api/errors'
import { useProviders, useSignIn, useSignUp, useTelegramSignedIn } from '../../api/queries'
import { useSessionEnded } from '../../api/signals'
import markUrl from '../../assets/lumina-disc-320.webp'
import { MarkApple, MarkGitHub, MarkGoogle, MarkTelegram } from '../../app/brand-icons'
import { IconBack, IconEye, IconEyeOff } from '../../app/icons'
import { Clip } from '../../ui/Img'
import { TelegramWait } from './Telegram'
import './auth.css'

/** Matches the server. Enforced there too — this only saves a round trip. */
const MIN_PASSWORD = 8
/** The server's support address (`lumina.api.failures.SUPPORT`). */
const SUPPORT = 'support@lumina-video.app'
/** The marketing site, where the Terms and the Privacy policy live. */
const SITE = 'https://lumina-video.app'

/** The order the buttons appear in. Google first: it is what most creators actually have. */
const ORDER = ['google', 'apple', 'github'] as const
type Provider = (typeof ORDER)[number]
const NAMES: Record<Provider, string> = { google: 'Google', apple: 'Apple', github: 'GitHub' }
const MARKS: Record<Provider, typeof MarkGoogle> = {
  google: MarkGoogle,
  apple: MarkApple,
  github: MarkGitHub,
}

/**
 * What came back from a provider, in words. `email_taken` has its own sentence because it is
 * the only one with an obvious next step.
 */
const PROVIDER_ERRORS: Record<string, string> = {
  access_denied: 'Sign-in was cancelled.',
  email_taken: 'That email already has an account here. Sign in with your password instead.',
  no_email: 'That provider did not share an email address, so there is nothing to sign in as.',
  signin_failed: 'That sign-in did not complete. Try again.',
  incomplete: 'That sign-in did not complete. Try again.',
}

/** Where to go once a provider's sign-in is back (`startProvider`). */
const GOING_KEY = 'lumina.going'

/** The episodes beside the form. */
const REEL = [
  { id: 'genie', style: 'Comedy · Anime' },
  { id: 'dog', style: 'Historical Cartoon' },
  { id: 'monkeys', style: '3D Clay' },
]

export function SignIn({ onDone }: { onDone: () => void }) {
  //: `/signup` opens on the new-account form: it is where the marketing site's "Start free"
  //: lands, and someone just told about free credits is not signing back in.
  const [mode, setMode] = useState<'in' | 'up'>(() =>
    window.location.pathname === '/signup' ? 'up' : 'in',
  )
  const up = mode === 'up'
  const [forgot, setForgot] = useState(false)
  //: "Continue with Telegram" open in place of the form.
  const [telegram, setTelegram] = useState(false)
  const telegramSignedIn = useTelegramSignedIn()
  const [email, setEmail] = useState('')
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [show, setShow] = useState(false)
  //: Said under the form when the form itself can tell what is wrong, before asking anyone.
  const [nudge, setNudge] = useState<string | null>(null)

  const signUp = useSignUp()
  const signIn = useSignIn()
  const providers = useProviders()
  const busy = signUp.isPending || signIn.isPending
  //: The server ended the session (it expired, or was revoked): said, not left as a mystery.
  const ended = useSessionEnded()

  /*
   * The result of a provider sign-in, read from the address once and wiped from it at once.
   *
   * It comes back in the fragment so it never reaches a server's logs or a Referer header, and
   * wiping it means a copied address or a screenshot does not carry a live session.
   */
  const [fromProvider, setFromProvider] = useState<string | null>(null)
  useEffect(() => {
    const hash = new URLSearchParams(window.location.hash.slice(1))
    const token = hash.get('token')
    const failed = hash.get('error')
    if (!token && !failed) return
    //: Where the person was going before the provider's page (`startProvider`), kept for it.
    let going = ''
    try {
      going = sessionStorage.getItem(GOING_KEY) ?? ''
      sessionStorage.removeItem(GOING_KEY)
    } catch {
      /* nothing was kept */
    }
    window.history.replaceState(
      null,
      '',
      window.location.pathname + window.location.search + (token ? going : ''),
    )
    if (token) {
      setToken(token)
      onDone()
    } else if (failed) {
      setFromProvider(failed)
    }
  }, [onDone])

  //: Opening "Forgot?" replaces the form under the pointer, so focus moves to its heading.
  const forgotHeading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    if (forgot) forgotHeading.current?.focus()
  }, [forgot])

  const switchTo = (next: 'in' | 'up') => {
    setMode(next)
    setNudge(null)
    signUp.reset()
    signIn.reset()
  }

  /*
   * Two operations, not one, and they fail differently on purpose: making an account with an
   * address already in use says so, because the person should sign in instead — while a bad
   * sign-in never says whether it was the address or the password, because that difference
   * would tell anyone which addresses have accounts.
   */
  const submit = () => {
    const address = email.trim()
    const problem = !/^\S+@\S+\.\S+$/.test(address)
      ? 'That doesn’t look like an email address.'
      : !password
        ? 'Type your password.'
        : password.length < MIN_PASSWORD
          ? up
            ? `Choose a password of at least ${MIN_PASSWORD} characters.`
            : 'That email and password don’t match. Try again, or use “Forgot?”.'
          : null
    setNudge(problem)
    if (problem) return
    if (up) {
      signUp.mutate(
        { email: address, password, display_name: name.trim() || undefined },
        { onSuccess: onDone },
      )
    } else {
      signIn.mutate({ email: address, password }, { onSuccess: onDone })
    }
  }

  const failed = up ? signUp.error : signIn.error
  const problem =
    nudge ??
    (failed
      ? messageOf(failed, 'Could not reach Lumina. Check your connection and try again.')
      : null) ??
    (fromProvider ? (PROVIDER_ERRORS[fromProvider] ?? PROVIDER_ERRORS.signin_failed!) : null)
  const googleOn = providers.data?.find((p) => p.id === 'google')?.enabled ?? false
  //: Apple joins the others once this server has it set up, rather than standing greyed out on
  //: every sign-in for a deployment that never will.
  const appleOn = providers.data?.find((p) => p.id === 'apple')?.enabled ?? false
  //: The same for Telegram: shown once this server has its bot.
  const telegramOn = providers.data?.find((p) => p.id === 'telegram')?.enabled ?? false
  const resetBody = encodeURIComponent(
    `Please help me back into my Lumina account${email.trim() ? `: ${email.trim()}` : ''}.`,
  )

  return (
    <div className="au">
      <div className="au-show">
        <span className="au-logo">
          <img src={markUrl} alt="" width="30" height="30" />
          Lumina
        </span>
        <Reel />
        <div className="au-pitch">
          <h2>Short videos, in every language your viewers speak.</h2>
          <p>Series, subtitles, dubbing and your own voice, in one studio.</p>
        </div>
      </div>

      <div className="au-card" key={forgot ? 'forgot' : telegram ? 'telegram' : 'form'}>
        {telegram ? (
          <>
            <button type="button" className="au-back" onClick={() => setTelegram(false)}>
              <IconBack />
              Other ways to sign in
            </button>
            <TelegramWait
              join={false}
              onDone={(session) => {
                if (!session) return
                telegramSignedIn(session)
                onDone()
              }}
              onCancel={() => setTelegram(false)}
            />
            <p className="au-legal">
              By continuing you agree to the{' '}
              <a href={`${SITE}/terms`} target="_blank" rel="noreferrer">
                Terms
              </a>{' '}
              and{' '}
              <a href={`${SITE}/privacy`} target="_blank" rel="noreferrer">
                Privacy policy
              </a>
              .
            </p>
          </>
        ) : forgot ? (
          /*
           * What a forgotten password can do today: the server can neither reset one nor send
           * email, so this offers the two ways back in that work, rather than a form that says
           * "check your inbox" for a link nobody is sending.
           */
          <>
            <button type="button" className="au-back" onClick={() => setForgot(false)}>
              <IconBack />
              Back to sign in
            </button>
            <div className="au-head">
              <h1 ref={forgotHeading} tabIndex={-1}>
                Forgot your password?
              </h1>
              <p>
                Lumina can’t send email yet, so there is no reset link to send. Ask support from the
                address you signed up with, and we will help you back in.
              </p>
            </div>
            <label className="au-field">
              <span>Email</span>
              <input
                type="email"
                autoComplete="email"
                placeholder="you@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </label>
            <a
              className="ui-go au-go"
              href={`mailto:${SUPPORT}?subject=Password%20reset&body=${resetBody}`}
            >
              Ask support for a reset
            </a>
            {googleOn ? (
              <>
                <div className="au-or">or</div>
                <p className="au-note">
                  If your account uses a Google address, Google opens the same account with no
                  password needed.
                </p>
                <ProviderButton id="google" enabled known busy={busy} />
              </>
            ) : null}
          </>
        ) : (
          <>
            <div className="au-seg" role="tablist" aria-label="Sign in or make an account">
              <button type="button" role="tab" aria-selected={!up} onClick={() => switchTo('in')}>
                Sign in
              </button>
              <button type="button" role="tab" aria-selected={up} onClick={() => switchTo('up')}>
                Create account
              </button>
            </div>
            <div className="au-head">
              <h1>{up ? 'Make your first short' : 'Welcome back'}</h1>
              {/* 500 is the server's WELCOME_CREDITS. */}
              <p>
                {up ? (
                  <>
                    <i aria-hidden="true" />
                    500 free credits to start. No card needed.
                  </>
                ) : (
                  'Pick up where you left off.'
                )}
              </p>
            </div>
            {ended && !up && !problem ? (
              <p className="au-msg calm" role="status">
                Your session ended. Sign in again, and you will land where you were.
              </p>
            ) : null}

            {/* Shown whether or not the server can use them: a button that vanishes leaves
                someone wondering whether they misremembered; one that is visibly off says why. */}
            <div className="au-provs">
              {ORDER.filter((id) => id !== 'apple' || appleOn).map((id) => (
                <ProviderButton
                  key={id}
                  id={id}
                  enabled={providers.data?.find((p) => p.id === id)?.enabled ?? false}
                  known={providers.isSuccess}
                  busy={busy}
                />
              ))}
              {telegramOn ? (
                <button
                  type="button"
                  className="au-prov"
                  data-provider="telegram"
                  disabled={busy}
                  onClick={() => setTelegram(true)}
                >
                  <MarkTelegram />
                  Continue with Telegram
                </button>
              ) : null}
            </div>

            <div className="au-or">or with email</div>

            <form
              className="au-form"
              noValidate
              onSubmit={(e) => {
                e.preventDefault()
                //: Disabled while a request is out; Enter must not get round that.
                if (!busy) submit()
              }}
            >
              {up ? (
                <label className="au-field">
                  <span>Your name</span>
                  <input
                    autoComplete="name"
                    placeholder="As your channel shows it"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                  />
                </label>
              ) : null}
              <label className="au-field">
                <span>Email</span>
                <input
                  type="email"
                  autoComplete="email"
                  placeholder="you@example.com"
                  value={email}
                  aria-invalid={nudge === 'That doesn’t look like an email address.' || undefined}
                  onChange={(e) => {
                    setEmail(e.target.value)
                    setNudge(null)
                  }}
                />
              </label>
              {/* A div, not a label: "Forgot?" is a button, and a button inside a label becomes
                  what the label clicks. */}
              <div className="au-field">
                <span className="au-row">
                  <label htmlFor="au-password">Password</label>
                  {up ? null : (
                    <button type="button" className="au-forgot" onClick={() => setForgot(true)}>
                      Forgot?
                    </button>
                  )}
                </span>
                <span className="au-pw">
                  <input
                    id="au-password"
                    type={show ? 'text' : 'password'}
                    autoComplete={up ? 'new-password' : 'current-password'}
                    placeholder={up ? `At least ${MIN_PASSWORD} characters` : 'Your password'}
                    value={password}
                    onChange={(e) => {
                      setPassword(e.target.value)
                      setNudge(null)
                    }}
                  />
                  <button
                    type="button"
                    className="au-eye"
                    aria-label={show ? 'Hide password' : 'Show password'}
                    aria-pressed={show}
                    //: Keeps the caret in the box: pressing the eye should not end the typing.
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => setShow((v) => !v)}
                  >
                    {show ? <IconEyeOff size={18} /> : <IconEye size={18} />}
                  </button>
                </span>
                {/* Only while making an account: length is all that is checked. */}
                {up && password ? (
                  <small
                    className="au-hint"
                    data-good={password.length >= MIN_PASSWORD || undefined}
                  >
                    {password.length >= MIN_PASSWORD
                      ? 'Long enough.'
                      : `At least ${MIN_PASSWORD} characters.`}
                  </small>
                ) : null}
              </div>
              {problem ? (
                <p className="au-msg" role="alert">
                  {problem}
                </p>
              ) : null}
              <button type="submit" className="ui-go au-go" disabled={busy}>
                {busy ? (
                  <span>
                    <i className="au-spin" aria-hidden="true" />
                    One moment…
                  </span>
                ) : up ? (
                  'Create account'
                ) : (
                  'Sign in'
                )}
              </button>
            </form>
            <p className="au-legal">
              By continuing you agree to the{' '}
              <a href={`${SITE}/terms`} target="_blank" rel="noreferrer">
                Terms
              </a>{' '}
              and{' '}
              <a href={`${SITE}/privacy`} target="_blank" rel="noreferrer">
                Privacy policy
              </a>
              .
            </p>
          </>
        )}
      </div>
    </div>
  )
}

/**
 * One provider's button. Dim for one of two unrelated reasons, and it says which: not set up
 * on this server, or the server cannot be reached — until the list has arrived, neither is known.
 */
function ProviderButton({
  id,
  enabled,
  known,
  busy,
}: {
  id: Provider
  enabled: boolean
  known: boolean
  busy: boolean
}) {
  const Mark = MARKS[id]
  return (
    <button
      type="button"
      className="au-prov"
      data-provider={id}
      disabled={!enabled || busy}
      aria-label={`Continue with ${NAMES[id]}${!enabled && known ? ' (not set up)' : ''}`}
      title={
        enabled
          ? undefined
          : known
            ? `${NAMES[id]} sign-in is not set up on this server`
            : 'Cannot reach the server. Check your connection.'
      }
      onClick={() => startProvider(id)}
    >
      <Mark />
      Continue with {NAMES[id]}
      {!enabled && known ? <em>not set up</em> : null}
    </button>
  )
}

/**
 * Hand the browser to a provider: a full navigation, since its consent screen refuses to be
 * framed. `next` is this page's own origin, so the token comes back to the origin that reads it.
 */
function startProvider(id: Provider) {
  const back = encodeURIComponent(window.location.origin)
  //: The provider sends the token back in the fragment, which replaces any screen this page was
  //: opened on (the landing's `/signup#/create?…&topic=…`): kept here until it is back.
  try {
    if (window.location.hash.startsWith('#/'))
      sessionStorage.setItem(GOING_KEY, window.location.hash)
  } catch {
    /* a blocked store: the Studio opens on Home */
  }
  window.location.href = `${API_BASE}/auth/oauth/${id}/start?next=${back}`
}

/**
 * The episodes, one playing at a time. Only where the reel is shown (a wide screen): a phone
 * never asks for the clips at all.
 */
function Reel() {
  const [at, setAt] = useState(0)
  const [wide, setWide] = useState(() => window.matchMedia('(min-width: 901px)').matches)
  useEffect(() => {
    const q = window.matchMedia('(min-width: 901px)')
    const changed = () => setWide(q.matches)
    q.addEventListener('change', changed)
    return () => q.removeEventListener('change', changed)
  }, [])
  useEffect(() => {
    if (!wide) return
    const t = window.setInterval(() => setAt((n) => (n + 1) % REEL.length), 4200)
    return () => window.clearInterval(t)
  }, [wide])
  if (!wide) return null
  return (
    <div className="au-reel" aria-hidden="true">
      {REEL.map((x, i) => (
        <figure key={x.id} data-on={i === at || undefined}>
          <Clip
            poster={`/examples/${x.id}.webp`}
            src={`/examples/${x.id}.mp4?v=2`}
            tint="#111"
            playing={i === at}
          />
          <figcaption>{x.style}</figcaption>
        </figure>
      ))}
    </div>
  )
}
