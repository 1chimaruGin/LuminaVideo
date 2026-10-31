/**
 * Sign in and sign up.
 *
 * One screen, two modes. The difference between them is a heading and a name field, so
 * splitting them into separate destinations would only cost the user a navigation to
 * discover they were in the wrong one.
 *
 * The mark leads here because this is the first thing anyone sees, and often the only place
 * the product gets to introduce itself. It is the real mark and the real wordmark, exactly as
 * the top bar draws them once someone is in.
 */
import { useEffect, useRef, useState } from 'react'

import { API_BASE, setToken } from '../../api/client'
import { messageOf } from '../../api/errors'
import { useProviders, useSignIn, useSignUp } from '../../api/queries'
import { useSessionEnded } from '../../api/signals'
import markUrl from '../../assets/lumina-disc-320.webp'
import { Beta } from '../Beta'
import { View } from '../Shell'
import { MarkApple, MarkGitHub, MarkGoogle } from '../brand-icons'
import { IconEye, IconEyeOff } from '../icons'

export function Auth({ onDone }: { onDone: () => void }) {
  // `/signup` opens on the create-account form: it is where the marketing site's "Start free"
  // lands, and someone who has just been told they get free credits is not signing back in.
  const [mode, setMode] = useState<'in' | 'up'>(() =>
    window.location.pathname === '/signup' ? 'up' : 'in',
  )
  const [email, setEmail] = useState('')
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  //: The "Forgot?" panel. Sign-in only: someone making an account has no password to forget.
  const [forgot, setForgot] = useState(false)
  const up = mode === 'up'

  const signUp = useSignUp()
  const signIn = useSignIn()
  const providers = useProviders()
  const busy = signUp.isPending || signIn.isPending
  //: The server ended the session (it expired, or was revoked): said, rather than leaving
  //: someone wondering why the Studio forgot them mid-edit.
  const ended = useSessionEnded()

  /**
   * Pick up the result of a provider sign-in.
   *
   * The callback redirects back here with the outcome in the URL fragment — a fragment
   * because it is never sent to a server, so the token stays out of access logs and Referer
   * headers. It is read once and wiped from the address bar immediately, so a copied URL or a
   * screenshot does not carry a live session.
   */
  const [fromProvider, setFromProvider] = useState<string | null>(null)
  useEffect(() => {
    const hash = new URLSearchParams(window.location.hash.slice(1))
    const token = hash.get('token')
    const failed = hash.get('error')
    if (!token && !failed) return

    window.history.replaceState(null, '', window.location.pathname + window.location.search)
    if (token) {
      setToken(token)
      onDone()
    } else if (failed) {
      setFromProvider(failed)
    }
  }, [onDone])

  // Opening the panel replaces the form under the pointer, so focus goes to its heading:
  // otherwise a screen reader is left on a button that no longer exists.
  const forgotHeading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    if (forgot) forgotHeading.current?.focus()
  }, [forgot])

  /**
   * Two operations, not one.
   *
   * They used to be the same call, which meant typing any address into the sign-in box signed
   * you in as its owner. They also fail differently on purpose: signing up with an address
   * that already exists says so, because the person needs to know they should sign in
   * instead — while a bad sign-in never says whether it was the address or the password,
   * because that difference is an oracle for which addresses are registered.
   */
  const submit = () => {
    const address = email.trim()
    if (!address || password.length < MIN_PASSWORD) return

    if (up) {
      signUp.mutate(
        { email: address, password, display_name: name.trim() || undefined },
        { onSuccess: onDone },
      )
    } else {
      signIn.mutate({ email: address, password }, { onSuccess: onDone })
    }
  }

  const problem = messageOf(
    up ? signUp.error : signIn.error,
    'Could not reach Lumina. Check your connection and try again.',
  )
  const ready = email.trim().length > 0 && password.length >= MIN_PASSWORD
  const googleOn = providers.data?.find((p) => p.id === 'google')?.enabled ?? false
  //: The board offers Google and GitHub. Apple joins them once this server has it set up,
  //: rather than standing greyed out on every sign-in for a deployment that never will.
  const appleOn = providers.data?.find((p) => p.id === 'apple')?.enabled ?? false

  //: What the reset request says, with the address when one has been typed.
  const resetBody = encodeURIComponent(
    `Please help me back into my Lumina account${email.trim() ? `: ${email.trim()}` : ''}.`,
  )

  const switchMode = () => {
    setMode(up ? 'in' : 'up')
    setForgot(false)
    signUp.reset()
    signIn.reset()
  }

  return (
    // No action bar: the button sits under the fields it submits, as the board draws it. In
    // the bar it was a screen's height away from the password box on a desktop.
    <View center>
      <div className="signin" data-mode={mode} data-forgot={forgot || undefined}>
        {forgot ? (
          // The board's reset page leads with the plain lockup, the mark beside the words.
          <span className="signin-mini">
            <img src={markUrl} alt="" />
            <span>
              <b>Lumina</b>
              <small>Creator Studio</small>
            </span>
          </span>
        ) : (
          <div className="signin-head">
            <img className="mark-hero" src={markUrl} alt="" />
            <div className="signin-lockup">
              {/* Lumina is the company; this app is its Creator Studio. */}
              <span className="signin-word">
                <b>Lumina</b>
                <small>Creator Studio</small>
              </span>
              <Beta align="center" />
            </div>
            <div className="signin-title">
              <h1>{up ? 'Make your first short' : 'Sign in to Lumina'}</h1>
              {/* 500 is the server's WELCOME_CREDITS. It used to promise credits "every month",
                  which nothing grants. */}
              <p>
                {up ? '500 free credits to start. No card needed.' : 'Pick up where you left off.'}
              </p>
            </div>
          </div>
        )}

        {forgot ? (
          /*
           * What a forgotten password can do today.
           *
           * The board draws a reset-by-email flow, and the server has neither the reset nor any
           * way to send email. A form that took an address and said "check your inbox" would
           * be a lie someone waits on; this says what is true and offers the two ways back in
           * that actually work.
           */
          <section className="card signin-forgot" aria-labelledby="forgot-title">
            <div className="signin-forgot-head">
              <h2 id="forgot-title" ref={forgotHeading} tabIndex={-1}>
                Forgot your password?
              </h2>
              <p>
                Lumina cannot send email yet, so there is no reset link to send. Ask support
                from the address you signed up with, and we will help you back in.
              </p>
            </div>
            <label className="field">
              <span>Email</span>
              <input
                type="email"
                name="email"
                autoComplete="email"
                placeholder="you@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </label>
            {/* Opens the person's own mail app with the request written, rather than a form
                that would say "check your inbox" for a link nobody is sending. */}
            <a
              className="btn primary block"
              href={`mailto:${SUPPORT}?subject=Password%20reset&body=${resetBody}`}
            >
              Ask support for a reset
            </a>
            {googleOn ? (
              <>
                <p className="signin-forgot-or">
                  If your account uses a Google address, Google opens the same account with no
                  password needed.
                </p>
                <button
                  type="button"
                  className="btn block"
                  data-provider="google"
                  onClick={() => startProvider('google')}
                >
                  <MarkGoogle />
                  Continue with Google
                </button>
              </>
            ) : null}
            <button type="button" className="signin-back" onClick={() => setForgot(false)}>
              Back to sign in
            </button>
          </section>
        ) : (
          <>
            {/* Google and GitHub are shown whether or not the server can use them.
                A button that vanishes leaves someone wondering whether they misremembered; one
                that is visibly off, with a reason, tells them — and tells whoever is deploying
                this exactly what is missing. */}
            <div className="oauth signin-oauth">
              {ORDER.filter((id) => id !== 'apple' || appleOn).map((id) => {
                const Mark = MARKS[id]
                const provider = providers.data?.find((p) => p.id === id)
                const enabled = provider?.enabled ?? false
                /*
                 * A button goes dim for two unrelated reasons, and naming the wrong one sends
                 * someone to the wrong fix. Unconfigured is a deployment question; unreachable
                 * is "the API is not running" — and until the list has actually arrived we
                 * know neither, because `enabled` falls back to false for both. Saying "not set
                 * up on this server" during an outage sends someone to check credentials that
                 * were never the problem.
                 */
                const known = providers.isSuccess
                return (
                  <button
                    key={id}
                    type="button"
                    className="btn"
                    data-provider={id}
                    // Sign-up shows the name only, three to a row; the full action is still
                    // what a screen reader hears.
                    aria-label={`Continue with ${NAMES[id]}${!enabled && known ? ' (not set up)' : ''}`}
                    disabled={!enabled || busy}
                    title={
                      enabled
                        ? undefined
                        : known
                          ? `${NAMES[id]} sign-in is not set up on this server`
                          : 'Cannot reach the server — check that the API is running'
                    }
                    onClick={() => startProvider(id)}
                  >
                    <span className="oauth-name">
                      <Mark />
                      <span>
                        {/* Google's button always says it in full: its branding rules allow
                            "Continue with Google", never the name alone. */}
                        <span className={id === 'google' ? undefined : 'signin-long'}>
                          Continue with{' '}
                        </span>
                        {NAMES[id]}
                      </span>
                    </span>
                    {!enabled && known ? <em className="off">not set up</em> : null}
                  </button>
                )
              })}
            </div>

            <div className="signin-or">or with email</div>

            <form
              className="signin-form"
              onSubmit={(e) => {
                e.preventDefault()
                // The button goes disabled while a request is out; Enter must not get round
                // that and send a second one.
                if (!busy) submit()
              }}
            >
              {up ? (
                <label className="field">
                  <span>Your name</span>
                  <input
                    type="text"
                    name="name"
                    autoComplete="name"
                    placeholder="As your channel shows it"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                  />
                </label>
              ) : null}
              <label className="field">
                <span>Email</span>
                <input
                  type="email"
                  name="email"
                  autoComplete="email"
                  placeholder="you@example.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                />
              </label>
              {/* A div, not a label: "Forgot?" is a button, and a button inside a label
                  becomes the thing the label clicks — tapping the word "Password" would open
                  the panel instead of putting the caret in the box. */}
              <div className="field">
                <div className="signin-pwhead">
                  <label htmlFor="signin-password">Password</label>
                  {up ? null : (
                    <button type="button" onClick={() => setForgot(true)}>
                      Forgot?
                    </button>
                  )}
                </div>
                {/* Shown on request, so a typo can be caught before it becomes the password —
                    there is no confirm field to catch it on sign-up. */}
                <span className="pw">
                  <input
                    id="signin-password"
                    type={showPassword ? 'text' : 'password'}
                    name="password"
                    autoComplete={up ? 'new-password' : 'current-password'}
                    placeholder={`At least ${MIN_PASSWORD} characters`}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    minLength={MIN_PASSWORD}
                  />
                  <button
                    type="button"
                    className="pw-toggle"
                    aria-label={showPassword ? 'Hide password' : 'Show password'}
                    aria-pressed={showPassword}
                    title={showPassword ? 'Hide password' : 'Show password'}
                    // Keeps the caret in the box: pressing the eye should not end the typing.
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => setShowPassword((v) => !v)}
                  >
                    {showPassword ? <IconEyeOff size={19} /> : <IconEye size={19} />}
                  </button>
                </span>
                {/* Only while signing up. Telling someone signing in that their password is
                    too short is telling them about the password they just typed, not about
                    ours. Length is all that is checked, so "long enough" is all it says. */}
                {up && password.length > 0 ? (
                  <small className="hint" data-good={password.length >= MIN_PASSWORD || undefined}>
                    {password.length < MIN_PASSWORD
                      ? `At least ${MIN_PASSWORD} characters.`
                      : 'Long enough.'}
                  </small>
                ) : null}
              </div>

              {ended && !problem ? (
                <p className="fineprint" role="status">
                  Your session ended. Sign in again.
                </p>
              ) : null}

              {fromProvider ? (
                <p className="fineprint" role="alert" data-bad>
                  {PROVIDER_ERRORS[fromProvider] ?? 'That sign-in did not complete. Try again.'}
                </p>
              ) : null}

              {problem ? (
                <p className="fineprint" role="alert" data-bad>
                  {problem}
                </p>
              ) : null}

              <button type="submit" className="btn primary block" disabled={!ready || busy}>
                {busy ? 'One moment…' : up ? 'Create account' : 'Sign in'}
              </button>
            </form>

            <p className="signin-swap">
              {up ? 'Already have an account? ' : 'New here? '}
              <button type="button" onClick={switchMode}>
                {up ? 'Sign in' : 'Create an account'}
              </button>
              {up ? null : ' — 500 credits free.'}
            </p>
          </>
        )}

        {/* The marketing site's own pages, so there is one wording of each. */}
        <p className="signin-legal" hidden={forgot}>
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
      </div>
    </View>
  )
}

/**
 * Hand the browser to a provider.
 *
 * A full navigation, not fetch: the provider's consent screen has to be rendered by the
 * browser, and it refuses to be framed or XHR'd.
 *
 * `next` is this page's own origin, so the callback returns to wherever the app was actually
 * opened. Without it the server sends everyone to one configured address — and `localhost` and
 * `127.0.0.1` are different origins to a browser, so the token would be stored under one and
 * read under the other, completing the handshake and still looking signed out.
 */
function startProvider(id: (typeof ORDER)[number]) {
  const back = encodeURIComponent(window.location.origin)
  window.location.href = `${API_BASE}/auth/oauth/${id}/start?next=${back}`
}

/** Matches the server. Enforced there too — this only saves a round trip. */
const MIN_PASSWORD = 8

/** The server's support address (`lumina.api.failures.SUPPORT`). */
const SUPPORT = 'support@lumina-video.app'

/** The marketing site, where the Terms and the Privacy policy live. */
const SITE = 'https://lumina-video.app'

/** The order the buttons appear in. Google first: it is what most creators actually have. */
const ORDER = ['google', 'apple', 'github'] as const

const NAMES: Record<string, string> = { google: 'Google', apple: 'Apple', github: 'GitHub' }

const MARKS: Record<(typeof ORDER)[number], typeof MarkGoogle> = {
  google: MarkGoogle,
  apple: MarkApple,
  github: MarkGitHub,
}

/**
 * What came back in the fragment, in words.
 *
 * `email_taken` earns its own sentence because it is the only one with an obvious next step:
 * the address already has a password account, so the person should use it.
 */
const PROVIDER_ERRORS: Record<string, string> = {
  access_denied: 'Sign-in was cancelled.',
  email_taken:
    'That email already has an account here. Sign in with your password instead.',
  no_email: 'That provider did not share an email address, so there is nothing to sign in as.',
  signin_failed: 'That sign-in did not complete. Try again.',
  incomplete: 'That sign-in did not complete. Try again.',
}
